"""
Motor automatizado e paramétrico de análise de focos de calor (INPE)
integrado à qualidade do ar (SISAM) com Geração de Linguagem Natural (PLN/NLG).

Arquitetura NLG (pipeline clássico de Reiter & Dale):
1. Ingestão e padronização paramétrica (município ou estado + período).
2. Motor analítico (dinâmica temporal, concentração, biomas, qualidade do ar OMS,
   correlação Spearman lag 0/1/2 e diagnóstico de fumaça local vs. regional).
3. Planejamento de conteúdo e documento (seleção de fatos, severidade, recomendações).
4. Realização linguística determinística (zero alucinação numérica) + hook opcional para LLM.
"""

from __future__ import annotations

import base64
import html as html_lib
import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import spearmanr


# Limite diário de MP2.5 recomendado pela OMS (2021): 15 µg/m³ (média 24h)
OMS_PM25_LIMITE_DIARIO = 15.0

# Faixas de referência para interpretação da qualidade do ar (MP2.5 em µg/m³)
FAIXAS_MP25 = [
    (0.0, 15.0, "Boa (dentro do limite OMS)"),
    (15.0, 25.0, "Moderada (acima da OMS)"),
    (25.0, 50.0, "Ruim"),
    (50.0, 75.0, "Muito Ruim"),
    (75.0, float("inf"), "Péssima / Crítica"),
]


def normalizar_texto(texto: Any) -> str:
    """Remove acentos, espaços extras e converte para maiúsculas para comparação segura."""
    if pd.isna(texto):
        return ""
    s = str(texto).strip()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return " ".join(s.upper().split())


def formatar_num_br(valor: float, casas: int = 1) -> str:
    """Formata número no padrão brasileiro (vírgula decimal e ponto de milhar)."""
    if casas == 0:
        return f"{valor:,.0f}".replace(",", ".")
    texto = f"{valor:,.{casas}f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


def classificar_mp25(valor: float) -> str:
    """Classifica concentração diária de MP2.5 (µg/m³)."""
    for minimo, maximo, rotulo in FAIXAS_MP25:
        if minimo <= valor < maximo:
            return rotulo
    return "Péssima / Crítica"


@dataclass
class ParametrosRelatorio:
    """Parâmetros que controlam toda a geração do relatório sem editar código."""

    regiao: str
    tipo_regiao: str  # "municipio" ou "estado"
    data_inicio: str  # "YYYY-MM-DD"
    data_fim: str  # "YYYY-MM-DD"
    caminho_focos: str
    uf_filtro: Optional[str] = None  # Recomendado quando tipo_regiao == "municipio"
    caminho_sisam: Optional[str] = None
    caminho_focos_comparacao: Optional[str] = None  # CSV de ano anterior (ex.: 2024) para variação interanual
    nome_exibicao: Optional[str] = None
    poluente_nome: str = "MP₂.₅"
    pasta_saida: str = "saidas"

    def slug(self) -> str:
        base = normalizar_texto(self.nome_exibicao or self.regiao).lower().replace(" ", "_")
        return f"{self.tipo_regiao}_{base}_{self.data_inicio}_a_{self.data_fim}"


# ==============================================================================
# CAMADA 1: INGESTÃO E PADRONIZAÇÃO
# ==============================================================================

def carregar_focos_inpe(params: ParametrosRelatorio) -> pd.DataFrame:
    """
    Carrega o CSV de focos do INPE, normaliza nomes e filtra por região e período.
    Suporta tanto o CSV anual de referência (id_bdq, lat, lon, data_pas, estado, municipio, bioma)
    quanto CSVs completos do BDQueimadas (com frp, risco_fogo, dia_sem_chuva, satelite).
    """
    df = pd.read_csv(params.caminho_focos, low_memory=False)
    df.columns = [c.strip().lower() for c in df.columns]

    # Identifica coluna de data/hora
    col_data = next(
        (c for c in ["data_pas", "datahora", "data_hora_gmt", "data"] if c in df.columns),
        None,
    )
    if col_data is None:
        raise ValueError(f"Coluna de data não encontrada no CSV de focos. Colunas: {list(df.columns)}")

    df["data_hora"] = pd.to_datetime(df[col_data], errors="coerce")
    df = df.dropna(subset=["data_hora"]).copy()
    df["data"] = df["data_hora"].dt.normalize()

    # Filtro temporal
    dt_ini = pd.to_datetime(params.data_inicio)
    dt_fim = pd.to_datetime(params.data_fim)
    df = df[(df["data"] >= dt_ini) & (df["data"] <= dt_fim)].copy()

    # Padronização espacial
    if "estado" in df.columns:
        df["estado_norm"] = df["estado"].map(normalizar_texto)
    if "municipio" in df.columns:
        df["municipio_norm"] = df["municipio"].map(normalizar_texto)

    tipo = params.tipo_regiao.strip().lower()
    alvo = normalizar_texto(params.regiao)

    if tipo == "municipio":
        if "municipio_norm" not in df.columns:
            raise ValueError("O CSV não possui coluna 'municipio' para filtro municipal.")
        mask = df["municipio_norm"] == alvo
        if params.uf_filtro and "estado_norm" in df.columns:
            mask = mask & (df["estado_norm"] == normalizar_texto(params.uf_filtro))
        df = df[mask].copy()
    elif tipo == "estado":
        if "estado_norm" not in df.columns:
            raise ValueError("O CSV não possui coluna 'estado' para filtro estadual.")
        df = df[df["estado_norm"] == alvo].copy()
    else:
        raise ValueError("tipo_regiao deve ser 'municipio' ou 'estado'.")

    # Limpeza numérica de coordenadas e colunas opcionais
    for col_num in ["lat", "lon", "frp", "risco_fogo", "dia_sem_chuva", "precipitacao"]:
        if col_num in df.columns:
            df[col_num] = pd.to_numeric(df[col_num], errors="coerce")

    return df


def carregar_sisam(caminho_sisam: str, data_inicio: str, data_fim: str) -> pd.DataFrame:
    """
    Carrega CSV exportado do SISAM (ex.: Posição,Data,MP₂.₅ (µg/m³)),
    converte datas e valores numéricos e ordena cronologicamente.
    """
    df = pd.read_csv(caminho_sisam, encoding="utf-8")

    col_data = next((c for c in df.columns if "data" in c.lower()), None)
    col_val = next(
        (c for c in df.columns if "mp" in c.lower() or "pm" in c.lower() or "co" in c.lower() or "µg" in c.lower()),
        None,
    )
    if col_data is None or col_val is None:
        # Fallback posicional para formato Posição,Data,Valor
        col_data = df.columns[1]
        col_val = df.columns[2]

    out = pd.DataFrame()
    out["data"] = pd.to_datetime(df[col_data], dayfirst=True, errors="coerce").dt.normalize()
    out["mp25"] = (
        df[col_val]
        .astype(str)
        .str.replace(",", ".", regex=False)
        .str.strip()
        .pipe(pd.to_numeric, errors="coerce")
    )
    out = out.dropna(subset=["data", "mp25"]).sort_values("data").drop_duplicates("data")

    dt_ini = pd.to_datetime(data_inicio)
    dt_fim = pd.to_datetime(data_fim)
    out = out[(out["data"] >= dt_ini) & (out["data"] <= dt_fim)].reset_index(drop=True)
    return out


# ==============================================================================
# CAMADA 2: MOTOR ANALÍTICO
# ==============================================================================

def calcular_metricas(
    df_focos: pd.DataFrame,
    params: ParametrosRelatorio,
    df_sisam: Optional[pd.DataFrame] = None,
) -> Tuple[Dict[str, Any], pd.DataFrame]:
    """
    Extrai estatísticas estruturadas dos focos e realiza o cruzamento
    estatístico com a série diária de MP2.5 do SISAM (quando disponível).
    """
    idx_dias = pd.date_range(params.data_inicio, params.data_fim, freq="D")
    n_dias_periodo = len(idx_dias)

    serie_diaria = pd.DataFrame({"data": idx_dias})
    if len(df_focos) > 0:
        contagem_dia = df_focos.groupby("data").size().rename("focos").reset_index()
        serie_diaria = serie_diaria.merge(contagem_dia, on="data", how="left")
    else:
        serie_diaria["focos"] = 0
    serie_diaria["focos"] = serie_diaria["focos"].fillna(0).astype(int)

    total_focos = int(serie_diaria["focos"].sum())
    dias_com_fogo = int((serie_diaria["focos"] > 0).sum())
    pct_dias_com_fogo = (dias_com_fogo / n_dias_periodo * 100.0) if n_dias_periodo else 0.0
    media_diaria = total_focos / n_dias_periodo if n_dias_periodo else 0.0
    media_dias_ativos = (total_focos / dias_com_fogo) if dias_com_fogo else 0.0

    # Dia de pico
    idx_pico = serie_diaria["focos"].idxmax()
    dia_pico = serie_diaria.loc[idx_pico, "data"].strftime("%d/%m/%Y") if total_focos > 0 else None
    focos_pico = int(serie_diaria.loc[idx_pico, "focos"]) if total_focos > 0 else 0

    # Concentração temporal (top 3 dias e top 10% dos dias)
    serie_ord = serie_diaria.sort_values("focos", ascending=False)
    top3_focos = int(serie_ord.head(3)["focos"].sum())
    pct_top3 = (top3_focos / total_focos * 100.0) if total_focos > 0 else 0.0

    # Série mensal
    serie_diaria["mes"] = serie_diaria["data"].dt.to_period("M")
    mensal = serie_diaria.groupby("mes")["focos"].sum()
    mes_critico_str = None
    mes_critico_focos = 0
    mes_critico_pct = 0.0
    if total_focos > 0 and len(mensal) > 0:
        mes_max = mensal.idxmax()
        mes_critico_focos = int(mensal.max())
        mes_critico_pct = mes_critico_focos / total_focos * 100.0
        meses_pt = {
            1: "janeiro", 2: "fevereiro", 3: "março", 4: "abril",
            5: "maio", 6: "junho", 7: "julho", 8: "agosto",
            9: "setembro", 10: "outubro", 11: "novembro", 12: "dezembro",
        }
        mes_critico_str = f"{meses_pt[mes_max.month]}/{mes_max.year}"

    # Tendência: comparação entre primeira e segunda metade do período
    meio = n_dias_periodo // 2
    focos_metade1 = int(serie_diaria.iloc[:meio]["focos"].sum()) if meio > 0 else 0
    focos_metade2 = int(serie_diaria.iloc[meio:]["focos"].sum()) if meio > 0 else 0
    texto_focos_metade1 = (
        f"{formatar_num_br(focos_metade1, 0)} "
        f"{'foco' if focos_metade1 == 1 else 'focos'}"
    )
    texto_focos_metade2 = (
        f"{formatar_num_br(focos_metade2, 0)} "
        f"{'foco' if focos_metade2 == 1 else 'focos'}"
    )
    if focos_metade1 == 0 and focos_metade2 == 0:
        tendencia = "estável sem ocorrências"
    elif focos_metade1 == 0 and focos_metade2 > 0:
        tendencia = f"passou de 0 focos na primeira metade para {texto_focos_metade2} na segunda"
    else:
        var_pct = (focos_metade2 - focos_metade1) / focos_metade1 * 100.0
        if var_pct >= 25:
            tendencia = (
                f"alta expressiva (+{formatar_num_br(var_pct, 0)}%; "
                f"{texto_focos_metade1} na 1ª metade e {texto_focos_metade2} na 2ª)"
            )
        elif var_pct <= -25:
            tendencia = (
                f"redução expressiva ({formatar_num_br(var_pct, 0)}%; "
                f"{texto_focos_metade1} na 1ª metade e {texto_focos_metade2} na 2ª)"
            )
        else:
            tendencia = (
                f"relativa estabilidade ({texto_focos_metade1} na 1ª metade "
                f"e {texto_focos_metade2} na 2ª)"
            )

    # Distribuição por bioma e municípios (quando estadual)
    biomas: List[Tuple[str, int, float]] = []
    if "bioma" in df_focos.columns and total_focos > 0:
        vc_b = df_focos["bioma"].fillna("Não informado").value_counts()
        for b, cnt in vc_b.items():
            biomas.append((str(b), int(cnt), cnt / total_focos * 100.0))

    top_municipios: List[Tuple[str, int, float]] = []
    if params.tipo_regiao.lower() == "estado" and "municipio" in df_focos.columns and total_focos > 0:
        vc_m = df_focos["municipio"].fillna("Não informado").value_counts().head(5)
        for m, cnt in vc_m.items():
            top_municipios.append((str(m).title(), int(cnt), cnt / total_focos * 100.0))

    # Colunas opcionais (caso CSV completo do BDQueimadas seja utilizado)
    extras: Dict[str, Any] = {}
    if "frp" in df_focos.columns and df_focos["frp"].notna().any():
        extras["frp_medio"] = float(df_focos["frp"].mean())
        extras["frp_max"] = float(df_focos["frp"].max())
    if "risco_fogo" in df_focos.columns and df_focos["risco_fogo"].notna().any():
        rf_valido = df_focos[df_focos["risco_fogo"] >= 0]["risco_fogo"]
        if len(rf_valido) > 0:
            extras["risco_fogo_medio"] = float(rf_valido.mean())
    if "dia_sem_chuva" in df_focos.columns and df_focos["dia_sem_chuva"].notna().any():
        dsc_valido = df_focos[df_focos["dia_sem_chuva"] >= 0]["dia_sem_chuva"]
        if len(dsc_valido) > 0:
            extras["dias_sem_chuva_medio"] = float(dsc_valido.mean())

    # Padrão de horário (turno predominante em hora local aproximada UTC-3 / UTC-4)
    turno_predominante = None
    if len(df_focos) > 0:
        # Satélite de referência AQUA passa ~13h30 local (~16h-17h UTC)
        horas = df_focos["data_hora"].dt.hour
        if len(horas) > 0:
            hora_moda = int(horas.mode().iloc[0])
            turno_predominante = f"{hora_moda:02d}h UTC (passagem típica do satélite de referência)"

    # Cruzamento com SISAM (MP2.5)
    ar_info: Optional[Dict[str, Any]] = None
    if df_sisam is not None and len(df_sisam) > 0:
        serie_diaria = serie_diaria.merge(df_sisam, on="data", how="left")
        ar_val = serie_diaria.dropna(subset=["mp25"]).copy()

        if len(ar_val) > 0:
            mp_medio = float(ar_val["mp25"].mean())
            mp_mediana = float(ar_val["mp25"].median())
            idx_max_ar = ar_val["mp25"].idxmax()
            mp_max = float(ar_val.loc[idx_max_ar, "mp25"])
            mp_max_data = ar_val.loc[idx_max_ar, "data"].strftime("%d/%m/%Y")
            mp_max_focos_no_dia = int(ar_val.loc[idx_max_ar, "focos"])

            dias_acima_oms = int((ar_val["mp25"] > OMS_PM25_LIMITE_DIARIO).sum())
            pct_acima_oms = dias_acima_oms / len(ar_val) * 100.0
            dias_ruins_ou_piores = int((ar_val["mp25"] >= 25.0).sum())

            # Correlação de Spearman com lag 0, lag 1 e lag 2 dias
            correlacoes: Dict[int, Tuple[Optional[float], Optional[float]]] = {}
            for lag in (0, 1, 2):
                tmp = serie_diaria[["focos", "mp25"]].copy()
                tmp["focos_lag"] = tmp["focos"].shift(lag)
                tmp = tmp.dropna()
                if len(tmp) >= 10 and tmp["focos_lag"].nunique() > 1 and tmp["mp25"].nunique() > 1:
                    rho, pval = spearmanr(tmp["focos_lag"], tmp["mp25"])
                    correlacoes[lag] = (float(rho), float(pval))
                else:
                    correlacoes[lag] = (None, None)

            melhor_lag = max(
                correlacoes.keys(),
                key=lambda k: correlacoes[k][0] if correlacoes[k][0] is not None else -999.0,
            )
            melhor_rho, melhor_p = correlacoes[melhor_lag]

            # Comparação dias com focos vs. sem focos
            dias_fogo_ar = ar_val[ar_val["focos"] > 0]["mp25"]
            dias_sem_ar = ar_val[ar_val["focos"] == 0]["mp25"]
            mp_com_fogo = float(dias_fogo_ar.mean()) if len(dias_fogo_ar) > 0 else None
            mp_sem_fogo = float(dias_sem_ar.mean()) if len(dias_sem_ar) > 0 else None

            # Diagnóstico de transporte atmosférico de fumaça (fogo regional vs. local)
            transporte_regional = False
            if mp_max >= 35.0 and mp_max_focos_no_dia <= 2:
                transporte_regional = True

            ar_info = {
                "dias_monitorados": int(len(ar_val)),
                "mp_medio": mp_medio,
                "mp_mediana": mp_mediana,
                "mp_max": mp_max,
                "mp_max_data": mp_max_data,
                "mp_max_focos_no_dia": mp_max_focos_no_dia,
                "classificacao_pico": classificar_mp25(mp_max),
                "classificacao_media": classificar_mp25(mp_medio),
                "dias_acima_oms": dias_acima_oms,
                "pct_acima_oms": pct_acima_oms,
                "dias_ruins_ou_piores": dias_ruins_ou_piores,
                "correlacoes": correlacoes,
                "melhor_lag": melhor_lag,
                "melhor_rho": melhor_rho,
                "melhor_p": melhor_p,
                "mp_com_fogo": mp_com_fogo,
                "mp_sem_fogo": mp_sem_fogo,
                "transporte_regional": transporte_regional,
            }

    # Determinação automática do Nível de Alerta Integrado (Fogo + Ar)
    nivel_alerta, justificativa_alerta = _classificar_alerta(
        total_focos=total_focos,
        tipo_regiao=params.tipo_regiao,
        pct_dias_com_fogo=pct_dias_com_fogo,
        ar_info=ar_info,
    )

    fatos: Dict[str, Any] = {
        "regiao": params.nome_exibicao or params.regiao.title(),
        "tipo_regiao": params.tipo_regiao.lower(),
        "uf_filtro": params.uf_filtro,
        "data_inicio": pd.to_datetime(params.data_inicio).strftime("%d/%m/%Y"),
        "data_fim": pd.to_datetime(params.data_fim).strftime("%d/%m/%Y"),
        "n_dias": n_dias_periodo,
        "total_focos": total_focos,
        "dias_com_fogo": dias_com_fogo,
        "pct_dias_com_fogo": pct_dias_com_fogo,
        "media_diaria": media_diaria,
        "media_dias_ativos": media_dias_ativos,
        "dia_pico": dia_pico,
        "focos_pico": focos_pico,
        "top3_focos": top3_focos,
        "pct_top3": pct_top3,
        "mes_critico": mes_critico_str,
        "mes_critico_focos": mes_critico_focos,
        "mes_critico_pct": mes_critico_pct,
        "tendencia": tendencia,
        "biomas": biomas,
        "top_municipios": top_municipios,
        "turno_predominante": turno_predominante,
        "extras": extras,
        "qualidade_ar": ar_info,
        "nivel_alerta": nivel_alerta,
        "justificativa_alerta": justificativa_alerta,
    }
    return fatos, serie_diaria


def _classificar_alerta(
    total_focos: int,
    tipo_regiao: str,
    pct_dias_com_fogo: float,
    ar_info: Optional[Dict[str, Any]],
) -> Tuple[str, str]:
    """Define o nível de alerta operacional combinando pressão de fogo e qualidade do ar."""
    score = 0
    # Critério de densidade/frequência de fogo adaptado à escala (município vs. estado)
    if tipo_regiao.lower() == "municipio":
        if total_focos >= 200 or pct_dias_com_fogo >= 30:
            score += 2
        elif total_focos >= 30 or pct_dias_com_fogo >= 10:
            score += 1
    else:
        if total_focos >= 5000 or pct_dias_com_fogo >= 50:
            score += 2
        elif total_focos >= 1000 or pct_dias_com_fogo >= 20:
            score += 1

    if ar_info:
        if ar_info["mp_max"] >= 50.0 or ar_info["pct_acima_oms"] >= 35.0:
            score += 2
        elif ar_info["mp_max"] >= 25.0 or ar_info["pct_acima_oms"] >= 15.0:
            score += 1

    if score >= 3:
        return (
            "CRÍTICO",
            "elevada incidência de queimadas associada a episódios agudos de degradação da qualidade do ar",
        )
    if score == 2:
        return (
            "ALTO",
            "atividade expressiva de fogo e/ou exposição recorrente a material particulado acima do limite da OMS",
        )
    if score == 1:
        return (
            "ATENÇÃO",
            "ocorrências moderadas que demandam monitoramento contínuo durante o período seco",
        )
    return (
        "BAIXO",
        "baixa incidência de focos de calor e qualidade do ar majoritariamente dentro dos padrões seguros",
    )


# ==============================================================================
# CAMADA 3 e 4: PLANEJAMENTO + REALIZAÇÃO LINGUÍSTICA (NLG)
# ==============================================================================

def _descrever_correlacao(rho: Optional[float], pval: Optional[float], lag: int) -> str:
    """Traduz o coeficiente de Spearman em linguagem acessível para tomadores de decisão."""
    if rho is None:
        return (
            "não foi possível estabelecer correlação estatística robusta devido ao baixo número "
            "de dias com variação simultânea de focos e poluição"
        )

    abs_r = abs(rho)
    if abs_r >= 0.60:
        forca = "forte"
    elif abs_r >= 0.35:
        forca = "moderada"
    elif abs_r >= 0.15:
        forca = "fraca a moderada"
    else:
        forca = "muito fraca ou ausente"

    direcao = "positiva" if rho > 0 else "negativa"
    sig = "estatisticamente significativa" if (pval is not None and pval < 0.05) else "sem significância estatística estrita (p ≥ 0,05)"
    unidade_dia = "dia" if lag == 1 else "dias"
    defasagem = "no mesmo dia (lag 0)" if lag == 0 else f"com defasagem de {lag} {unidade_dia} após os focos (lag {lag})"

    return (
        f"associação **{forca} e {direcao}** (Spearman ρ = {formatar_num_br(rho, 2)}, {sig}) "
        f"observada {defasagem}"
    )


def gerar_texto_relatorio(
    fatos: Dict[str, Any],
    realizador_llm: Optional[Callable[[Dict[str, Any]], str]] = None,
) -> str:
    """
    Realização linguística (Surface Realization).
    Por padrão utiliza o motor determinístico baseado em regras e fatos (0% alucinação).
    Se `realizador_llm` for fornecido, delega a redação recebendo exclusivamente o JSON de fatos.
    """
    if realizador_llm is not None:
        return realizador_llm(fatos)

    regiao = fatos["regiao"]
    escala = "no município" if fatos["tipo_regiao"] == "municipio" else "no estado"
    escala_label = "Município" if fatos["tipo_regiao"] == "municipio" else "Estado"
    total_f = formatar_num_br(fatos["total_focos"], 0)
    ar = fatos["qualidade_ar"]

    linhas: List[str] = []
    linhas.append(f"# Relatório Situacional de Queimadas e Qualidade do Ar — {regiao}")
    linhas.append(
        f"**Período analisado:** {fatos['data_inicio']} a {fatos['data_fim']} ({fatos['n_dias']} dias) | "
        f"**Escala:** {escala_label} | "
        f"**Nível de Alerta Integrado:** `{fatos['nivel_alerta']}`"
    )
    linhas.append("O nível de alerta é uma classificação automática deste projeto; não é um alerta oficial.")
    linhas.append("")

    # 1. Resumo Executivo
    linhas.append("## 1. Resumo Executivo")
    if fatos["total_focos"] == 0:
        linhas.append(
            f"Durante o período de {fatos['data_inicio']} a {fatos['data_fim']}, **não foram registrados focos de calor** "
            f"pelo satélite de referência do INPE {escala} de **{regiao}**. "
            f"O cenário é classificado como de alerta **{fatos['nivel_alerta']}**, pois apresenta {fatos['justificativa_alerta']}."
        )
    else:
        resumo_ar = ""
        if ar:
            resumo_ar = (
                f" No monitoramento atmosférico (SISAM), o material particulado fino (MP₂.₅) atingiu média de "
                f"**{formatar_num_br(ar['mp_medio'], 1)} µg/m³** e pico máximo de **{formatar_num_br(ar['mp_max'], 1)} µg/m³** "
                f"em {ar['mp_max_data']}, superando o limite diário da OMS (15 µg/m³) em **{ar['dias_acima_oms']} dias** "
                f"({formatar_num_br(ar['pct_acima_oms'], 1)}% do período)."
            )
        linhas.append(
            f"Entre {fatos['data_inicio']} e {fatos['data_fim']}, foram detectados **{total_f} focos de calor** "
            f"{escala} de **{regiao}**, distribuídos ao longo de **{fatos['dias_com_fogo']} dias distintos** "
            f"({formatar_num_br(fatos['pct_dias_com_fogo'], 1)}% do intervalo). "
            f"O quadro geral recebe classificação de alerta **{fatos['nivel_alerta']}**, refletindo {fatos['justificativa_alerta']}."
            f"{resumo_ar}"
        )
    linhas.append("")

    # 2. Dinâmica dos Focos de Calor
    linhas.append("## 2. Dinâmica Temporal e Territorial dos Focos de Calor")
    if fatos["total_focos"] > 0:
        linhas.append(
            f"- **Volume e cadência:** A média foi de **{formatar_num_br(fatos['media_diaria'], 2)} focos/dia** "
            f"considerando todo o período (subindo para **{formatar_num_br(fatos['media_dias_ativos'], 1)} focos/dia** "
            f"nos dias com registro ativo)."
        )
        linhas.append(
            f"- **Concentração e pico crítico:** O dia mais severo ocorreu em **{fatos['dia_pico']}**, "
            f"com **{formatar_num_br(fatos['focos_pico'], 0)} focos** em 24 horas. Os 3 dias mais críticos concentraram "
            f"**{formatar_num_br(fatos['pct_top3'], 1)}%** de todas as detecções ({formatar_num_br(fatos['top3_focos'], 0)} focos), "
            f"indicando episódios agudos em vez de distribuição uniforme."
        )
        if fatos["mes_critico"]:
            linhas.append(
                f"- **Sazonalidade e tendência:** O mês de maior pressão foi **{fatos['mes_critico']}**, "
                f"concentrando **{formatar_num_br(fatos['mes_critico_focos'], 0)} focos** "
                f"({formatar_num_br(fatos['mes_critico_pct'], 1)}% do total). "
                f"A trajetória temporal aponta **{fatos['tendencia']}**."
            )
        comp = fatos.get("comparacao_anual")
        if comp:
            if comp["variacao_pct"] is None:
                linhas.append(
                    f"- **Comparação interanual ({comp['ano_anterior']}):** Não havia registros no mesmo recorte "
                    f"de {comp['ano_anterior']} (0 focos contra {total_f} no período atual)."
                )
            else:
                sinal_c = "aumento" if comp["variacao_pct"] >= 0 else "redução"
                linhas.append(
                    f"- **Comparação interanual ({comp['ano_anterior']}):** Observou-se **{sinal_c} de "
                    f"{formatar_num_br(abs(comp['variacao_pct']), 1)}%** frente ao mesmo período de {comp['ano_anterior']} "
                    f"({formatar_num_br(comp['total_focos_anterior'], 0)} focos em {comp['ano_anterior']} vs. {total_f} no recorte atual)."
                )
        if fatos["biomas"]:
            desc_biomas = ", ".join(
                f"{b} ({formatar_num_br(cnt, 0)} focos; {formatar_num_br(pct, 1)}%)"
                for b, cnt, pct in fatos["biomas"][:3]
            )
            linhas.append(f"- **Biomas atingidos:** {desc_biomas}.")

        if fatos["top_municipios"]:
            desc_mun = ", ".join(
                f"{m} ({formatar_num_br(cnt, 0)} focos; {formatar_num_br(pct, 1)}%)"
                for m, cnt, pct in fatos["top_municipios"]
            )
            linhas.append(f"- **Municípios mais pressionados (Top 5):** {desc_mun}.")

        extras = fatos["extras"]
        if extras:
            partes_ex = []
            if "frp_medio" in extras:
                partes_ex.append(
                    f"intensidade radiativa (FRP) média de {formatar_num_br(extras['frp_medio'], 1)} MW "
                    f"(máxima de {formatar_num_br(extras['frp_max'], 1)} MW)"
                )
            if "risco_fogo_medio" in extras:
                partes_ex.append(f"risco de fogo médio de {formatar_num_br(extras['risco_fogo_medio'], 2)}")
            if "dias_sem_chuva_medio" in extras:
                partes_ex.append(f"média de {formatar_num_br(extras['dias_sem_chuva_medio'], 1)} dias sem chuva")
            if partes_ex:
                linhas.append(f"- **Severidade física e meteorológica:** {', '.join(partes_ex)}.")
    else:
        linhas.append("Não há registros de focos ativos para detalhamento temporal ou territorial no recorte selecionado.")
    linhas.append("")

    # 3. Qualidade do Ar e Relação com o Fogo
    linhas.append("## 3. Impacto na Qualidade do Ar (SISAM) e Relação com o Fogo")
    if ar is None:
        linhas.append(
            "Dados de qualidade do ar (SISAM) não foram fornecidos para este recorte; "
            "a análise restringe-se ao monitoramento de focos de calor."
        )
    else:
        linhas.append(
            f"A série do SISAM contemplou **{ar['dias_monitorados']} dias** com medições de MP₂.₅. "
            f"A concentração média foi de **{formatar_num_br(ar['mp_medio'], 1)} µg/m³** "
            f"(mediana de {formatar_num_br(ar['mp_mediana'], 1)} µg/m³), classificada como **{ar['classificacao_media']}**. "
            f"O episódio mais crítico ocorreu em **{ar['mp_max_data']}**, alcançando **{formatar_num_br(ar['mp_max'], 1)} µg/m³** "
            f"— patamar considerado **{ar['classificacao_pico']}** ({formatar_num_br(ar['mp_max'] / OMS_PM25_LIMITE_DIARIO, 1)}× "
            f"acima da diretriz diária da OMS)."
        )
        linhas.append("")

        desc_corr = _descrever_correlacao(ar["melhor_rho"], ar["melhor_p"], ar["melhor_lag"])
        linhas.append(f"- **Relação estatística Fogo × MP₂.₅:** Identificou-se {desc_corr}.")

        if ar["mp_com_fogo"] is not None and ar["mp_sem_fogo"] is not None:
            diff = ar["mp_com_fogo"] - ar["mp_sem_fogo"]
            sinal = "superior" if diff > 0 else "inferior"
            linhas.append(
                f"- **Comparação direta de exposição:** Nos dias com ocorrência local de fogo, a média de MP₂.₅ foi de "
                f"**{formatar_num_br(ar['mp_com_fogo'], 1)} µg/m³**, valor {formatar_num_br(abs(diff), 1)} µg/m³ {sinal} "
                f"ao observado nos dias sem focos locais (**{formatar_num_br(ar['mp_sem_fogo'], 1)} µg/m³**)."
            )

        if ar["transporte_regional"]:
            linhas.append(
                f"- **Diagnóstico de pluma regional (interpretação importante):** No dia do pico máximo de poluição "
                f"({ar['mp_max_data']}, {formatar_num_br(ar['mp_max'], 1)} µg/m³), foram detectados apenas "
                f"**{ar['mp_max_focos_no_dia']} foco(s) local(is)** dentro da região. Esse padrão é compatível com a hipótese de "
                f"**transporte atmosférico de fumaça** de outras áreas, mas os dados locais, sozinhos, não confirmam a origem "
                f"da poluição. A qualidade do ar também pode depender do contexto regional."
            )
        elif ar["melhor_lag"] > 0 and ar["melhor_rho"] is not None and ar["melhor_rho"] > 0.25:
            linhas.append(
                f"- **Defasagem observada:** A associação mais forte ocorreu **{ar['melhor_lag']} "
                f"{'dia' if ar['melhor_lag'] == 1 else 'dias'}** após os focos. Esse padrão não demonstra, por si só, "
                f"que os focos causaram a variação do MP₂.₅."
            )
    linhas.append("")

    # 4. Recomendações Acionáveis (adaptadas ao Nível de Alerta)
    linhas.append("## 4. Recomendações para Tomada de Decisão")
    alerta = fatos["nivel_alerta"]
    if alerta == "CRÍTICO":
        linhas.append(
            "- **Defesa Civil e Brigadas:** Acionar estado de prontidão máxima nas áreas de maior recorrência"
            + (f" (priorizando {', '.join(m for m, _, _ in fatos['top_municipios'][:3])})" if fatos["top_municipios"] else "")
            + ", reforçando aceiros preventivos e resposta rápida em horários de pico."
        )
        linhas.append(
            "- **Saúde Pública:** Emitir alertas à população para evitar atividades físicas ao ar livre nos dias de "
            "MP₂.₅ acima de 25 µg/m³, orientando grupos vulneráveis (crianças, idosos, asmáticos e cardiopatas) "
            "e preparando unidades de pronto atendimento para aumento de demanda respiratória."
        )
        linhas.append(
            "- **Fiscalização e Comunicação:** Intensificar monitoramento diário integrado (focos + plumas de fumaça) "
            "e restringir autorizações de queima controlada durante a janela seca."
        )
    elif alerta == "ALTO":
        linhas.append(
            "- **Prevenção e Combate:** Direcionar patrulhamento e monitoramento preventivo para os corredores de maior "
            "incidência, especialmente no período de transição seca."
        )
        linhas.append(
            "- **Saúde Ambiental:** Acompanhar diariamente os boletins do SISAM e divulgar avisos preventivos sempre que "
            "o MP₂.₅ ultrapassar 15 µg/m³ (limite da OMS)."
        )
    elif alerta == "ATENÇÃO":
        linhas.append(
            "- **Monitoramento Contínuo:** Manter vigilância semanal sobre novos focos e variação de umidade/seca, "
            "preparando equipes locais antes do agravamento sazonal."
        )
        linhas.append(
            "- **Educação e Prevenção:** Promover campanhas de prevenção contra uso irregular do fogo em áreas rurais e periurbanas."
        )
    else:
        linhas.append(
            "- **Manutenção Preventiva:** Cenário sob controle no recorte analisado; manter rotina padrão de monitoramento "
            "por satélite e atualização periódica das séries de qualidade do ar."
        )

    return "\n".join(linhas)


# ==============================================================================
# VISUALIZAÇÃO E EXPORTAÇÃO
# ==============================================================================

def gerar_painel_grafico(
    df_focos: pd.DataFrame,
    serie_diaria: pd.DataFrame,
    fatos: Dict[str, Any],
    caminho_png: Optional[str] = None,
) -> plt.Figure:
    """Gera painel visual com 2 ou 3 gráficos integrados (série temporal, mensal/espacial)."""
    tem_ar = "mp25" in serie_diaria.columns and serie_diaria["mp25"].notna().any()
    n_cols = 2
    fig, axes = plt.subplots(2, n_cols, figsize=(14, 9), dpi=120)
    fig.suptitle(
        f"Painel Analítico: {fatos['regiao']} ({fatos['data_inicio']} a {fatos['data_fim']}) — Alerta {fatos['nivel_alerta']}",
        fontsize=13,
        fontweight="bold",
        y=0.98,
    )

    # Painel 1 (Superior Esquerdo): Série diária Focos x MP2.5
    ax1 = axes[0, 0]
    ax1.bar(serie_diaria["data"], serie_diaria["focos"], color="#d95f02", alpha=0.75, label="Focos de calor / dia")
    ax1.set_ylabel("Focos de calor", color="#d95f02", fontweight="bold")
    ax1.tick_params(axis="y", labelcolor="#d95f02")
    ax1.set_title("Evolução Diária: Focos de Calor vs. MP₂.₅" if tem_ar else "Evolução Diária de Focos de Calor")
    ax1.xaxis.set_major_formatter(mdates.DateFormatter("%b/%y"))
    ax1.grid(axis="y", linestyle="--", alpha=0.3)

    if tem_ar:
        ax1_r = ax1.twinx()
        ax1_r.plot(serie_diaria["data"], serie_diaria["mp25"], color="#1b4f72", linewidth=1.6, label="MP₂.₅ (µg/m³)")
        ax1_r.axhline(OMS_PM25_LIMITE_DIARIO, color="#c0392b", linestyle="--", linewidth=1.1, label="Limite OMS (15 µg/m³)")
        ax1_r.set_ylabel("MP₂.₅ (µg/m³)", color="#1b4f72", fontweight="bold")
        ax1_r.tick_params(axis="y", labelcolor="#1b4f72")
        h1, l1 = ax1.get_legend_handles_labels()
        h2, l2 = ax1_r.get_legend_handles_labels()
        ax1.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=8)
    else:
        ax1.legend(loc="upper left", fontsize=8)

    # Painel 2 (Superior Direito): Agregado Mensal
    ax2 = axes[0, 1]
    mensal = serie_diaria.groupby(serie_diaria["data"].dt.to_period("M"))["focos"].sum()
    meses_lbl = [f"{p.month:02d}/{str(p.year)[2:]}" for p in mensal.index]
    ax2.bar(meses_lbl, mensal.values, color="#e67e22", alpha=0.85)
    ax2.set_title("Total Mensal de Focos de Calor")
    ax2.set_ylabel("Focos")
    ax2.tick_params(axis="x", rotation=45)
    ax2.grid(axis="y", linestyle="--", alpha=0.3)

    # Painel 3 (Inferior Esquerdo): Distribuição Espacial (Lat/Lon)
    ax3 = axes[1, 0]
    if len(df_focos) > 0 and {"lat", "lon"}.issubset(df_focos.columns):
        amostra = df_focos.sample(min(len(df_focos), 5000), random_state=42)
        ax3.scatter(amostra["lon"], amostra["lat"], s=10, alpha=0.55, color="#c0392b")
        ax3.set_title(f"Distribuição Espacial dos Focos ({len(df_focos)} registros)")
        ax3.set_xlabel("Longitude")
        ax3.set_ylabel("Latitude")
        ax3.grid(True, linestyle="--", alpha=0.3)
    else:
        ax3.text(0.5, 0.5, "Sem coordenadas para plotagem", ha="center", va="center")
        ax3.set_title("Distribuição Espacial")

    # Painel 4 (Inferior Direito): Qualidade do Ar (Faixas) ou Biomas
    ax4 = axes[1, 1]
    if tem_ar:
        ar_vals = serie_diaria["mp25"].dropna()
        bins = [0, 15, 25, 50, 75, max(100, ar_vals.max() + 1)]
        labels = ["Boa\n(≤15)", "Moderada\n(15-25)", "Ruim\n(25-50)", "Muito Ruim\n(50-75)", "Péssima\n(>75)"]
        cats = pd.cut(ar_vals, bins=bins, labels=labels, right=True, include_lowest=True)
        cont = cats.value_counts().reindex(labels, fill_value=0)
        cores = ["#27ae60", "#f1c40f", "#e67e22", "#e74c3c", "#8e44ad"]
        ax4.bar(cont.index, cont.values, color=cores, alpha=0.85)
        ax4.set_title("Dias por Faixa de Qualidade do Ar (MP₂.₅)")
        ax4.set_ylabel("Quantidade de dias")
        ax4.grid(axis="y", linestyle="--", alpha=0.3)
    elif fatos["biomas"]:
        nomes = [b[0] for b in fatos["biomas"][:5]]
        vals = [b[1] for b in fatos["biomas"][:5]]
        ax4.barh(nomes[::-1], vals[::-1], color="#16a085", alpha=0.85)
        ax4.set_title("Focos por Bioma")
        ax4.set_xlabel("Quantidade de focos")
        ax4.grid(axis="x", linestyle="--", alpha=0.3)
    else:
        ax4.text(0.5, 0.5, "Sem dados adicionais", ha="center", va="center")

    plt.tight_layout(rect=[0, 0, 1, 0.95])
    if caminho_png:
        Path(caminho_png).parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(caminho_png, bbox_inches="tight")
    return fig


def _comparar_ano_anterior(params: ParametrosRelatorio, total_atual: int) -> Optional[Dict[str, Any]]:
    """Compara o total de focos do período atual com o mesmo intervalo no ano anterior."""
    if not params.caminho_focos_comparacao or not os.path.exists(params.caminho_focos_comparacao):
        return None
    dt_ini_ant = pd.to_datetime(params.data_inicio) - pd.DateOffset(years=1)
    dt_fim_ant = pd.to_datetime(params.data_fim) - pd.DateOffset(years=1)
    params_ant = ParametrosRelatorio(
        regiao=params.regiao,
        tipo_regiao=params.tipo_regiao,
        uf_filtro=params.uf_filtro,
        data_inicio=dt_ini_ant.strftime("%Y-%m-%d"),
        data_fim=dt_fim_ant.strftime("%Y-%m-%d"),
        caminho_focos=params.caminho_focos_comparacao,
    )
    df_ant = carregar_focos_inpe(params_ant)
    total_ant = int(len(df_ant))
    variacao_pct = ((total_atual - total_ant) / total_ant * 100.0) if total_ant > 0 else None
    return {
        "ano_anterior": int(dt_ini_ant.year),
        "periodo_anterior": f"{dt_ini_ant.strftime('%d/%m/%Y')} a {dt_fim_ant.strftime('%d/%m/%Y')}",
        "total_focos_anterior": total_ant,
        "variacao_pct": variacao_pct,
    }


def _md_linha_para_html(texto: str) -> str:
    """Converte marcações simples de negrito e código inline para HTML seguro."""
    esc = html_lib.escape(texto)
    esc = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc)
    esc = re.sub(r"_(.+?)_", r"<em>\1</em>", esc)
    esc = re.sub(r"`(.+?)`", r"<code>\1</code>", esc)
    return esc


def gerar_html_relatorio(
    fatos: Dict[str, Any],
    texto_md: str,
    caminho_png: Optional[str] = None,
) -> str:
    """Gera um relatório HTML moderno, responsivo e autocontido com gráfico embutido."""
    cores_alerta = {
        "CRÍTICO": ("#991b1b", "#fee2e2"),
        "ALTO": ("#9a3412", "#ffedd5"),
        "ATENÇÃO": ("#854d0e", "#fef9c3"),
        "BAIXO": ("#166534", "#dcfce7"),
    }
    cor_fg, cor_bg = cores_alerta.get(fatos["nivel_alerta"], ("#1f2937", "#f3f4f6"))

    # Converte o Markdown estruturado para HTML limpo
    blocos_html: List[str] = []
    em_lista = False
    for linha in texto_md.splitlines():
        s = linha.strip()
        if not s:
            if em_lista:
                blocos_html.append("</ul>")
                em_lista = False
            continue
        if s.startswith("# "):
            continue  # Título principal já está no cabeçalho visual
        if s.startswith("**Período analisado:**"):
            continue  # Metadados já estão nos badges do cabeçalho
        if s.startswith("## "):
            if em_lista:
                blocos_html.append("</ul>")
                em_lista = False
            blocos_html.append(f"<h2>{_md_linha_para_html(s[3:])}</h2>")
        elif s.startswith("- "):
            if not em_lista:
                blocos_html.append("<ul>")
                em_lista = True
            blocos_html.append(f"<li>{_md_linha_para_html(s[2:])}</li>")
        else:
            if em_lista:
                blocos_html.append("</ul>")
                em_lista = False
            blocos_html.append(f"<p>{_md_linha_para_html(s)}</p>")
    if em_lista:
        blocos_html.append("</ul>")

    img_html = ""
    if caminho_png and os.path.exists(caminho_png):
        b64 = base64.b64encode(Path(caminho_png).read_bytes()).decode("ascii")
        img_html = (
            '<section class="card"><h2>Painel Visual Integrado</h2>'
            f'<img src="data:image/png;base64,{b64}" alt="Painel Analítico" class="chart-img" />'
            "</section>"
        )

    ar = fatos.get("qualidade_ar")
    comp = fatos.get("comparacao_anual")
    card_comp = ""
    if comp:
        var_txt = "N/A" if comp["variacao_pct"] is None else f"{comp['variacao_pct']:+.1f}%".replace(".", ",")
        card_comp = (
            f'<div class="kpi"><span class="kpi-label">Variação vs. {comp["ano_anterior"]}</span>'
            f'<span class="kpi-val">{var_txt}</span></div>'
        )
    card_ar = (
        f'<div class="kpi"><span class="kpi-label">MP₂.₅ Máximo (SISAM)</span>'
        f'<span class="kpi-val">{formatar_num_br(ar["mp_max"], 1)} µg/m³</span></div>'
        f'<div class="kpi"><span class="kpi-label">Dias acima da OMS</span>'
        f'<span class="kpi-val">{ar["dias_acima_oms"]} dias</span></div>'
        if ar
        else ""
    )

    escala_lbl = "Município" if fatos["tipo_regiao"] == "municipio" else "Estado"
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Relatório Ambiental — {html_lib.escape(fatos['regiao'])}</title>
<style>
  body {{ font-family: 'Segoe UI', system-ui, -apple-system, sans-serif; background: #f8fafc; color: #1e293b; margin: 0; padding: 24px; line-height: 1.6; }}
  .container {{ max-width: 980px; margin: 0 auto; }}
  .hero {{ background: linear-gradient(135deg, #0f172a, #1e3a5f); color: #fff; padding: 28px 32px; border-radius: 14px; margin-bottom: 20px; box-shadow: 0 8px 24px rgba(15,23,42,0.12); }}
  .hero h1 {{ margin: 0 0 8px 0; font-size: 1.65rem; }}
  .meta {{ font-size: 0.92rem; opacity: 0.9; display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }}
  .badge {{ display: inline-block; padding: 4px 12px; border-radius: 999px; font-weight: 700; font-size: 0.82rem; color: {cor_fg}; background: {cor_bg}; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 14px; margin-bottom: 20px; }}
  .kpi {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 16px 18px; box-shadow: 0 2px 6px rgba(15,23,42,0.04); }}
  .kpi-label {{ display: block; font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.04em; color: #64748b; margin-bottom: 4px; }}
  .kpi-val {{ font-size: 1.35rem; font-weight: 700; color: #0f172a; }}
  .card {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 14px; padding: 24px 28px; margin-bottom: 20px; box-shadow: 0 2px 8px rgba(15,23,42,0.04); }}
  .card h2 {{ color: #0f172a; font-size: 1.18rem; border-bottom: 2px solid #e2e8f0; padding-bottom: 6px; margin-top: 22px; }}
  .card h2:first-child {{ margin-top: 0; }}
  .card ul {{ padding-left: 20px; }}
  .card li {{ margin-bottom: 8px; }}
  .chart-img {{ width: 100%; height: auto; border-radius: 8px; margin-top: 8px; }}
  footer {{ text-align: center; font-size: 0.82rem; color: #64748b; margin-top: 16px; }}
</style>
</head>
<body>
  <div class="container">
    <header class="hero">
      <h1>Relatório Situacional de Queimadas e Qualidade do Ar — {html_lib.escape(fatos['regiao'])}</h1>
      <div class="meta">
        <span><strong>Período:</strong> {fatos['data_inicio']} a {fatos['data_fim']} ({fatos['n_dias']} dias)</span>
        <span><strong>Escala:</strong> {escala_lbl}</span>
        <span class="badge">ALERTA {fatos['nivel_alerta']}</span>
      </div>
    </header>
    <section class="kpis">
      <div class="kpi"><span class="kpi-label">Total de Focos</span><span class="kpi-val">{formatar_num_br(fatos['total_focos'], 0)}</span></div>
      <div class="kpi"><span class="kpi-label">Dias com Fogo</span><span class="kpi-val">{fatos['dias_com_fogo']} ({formatar_num_br(fatos['pct_dias_com_fogo'], 1)}%)</span></div>
      <div class="kpi"><span class="kpi-label">Pico Diário</span><span class="kpi-val">{formatar_num_br(fatos['focos_pico'], 0)} ({fatos['dia_pico'] or '-'})</span></div>
      {card_comp}
      {card_ar}
    </section>
    <main class="card">
      {''.join(blocos_html)}
    </main>
    {img_html}
    <footer>Gerado automaticamente via pipeline paramétrico em PLN • Fontes: INPE Programa Queimadas &amp; SISAM</footer>
  </div>
</body>
</html>"""


def executar_pipeline_relatorio(
    params: ParametrosRelatorio,
    realizador_llm: Optional[Callable[[Dict[str, Any]], str]] = None,
    salvar_arquivos: bool = True,
    mostrar_grafico: bool = True,
) -> Dict[str, Any]:
    """
    Função principal paramétrica: executa todo o fluxo de ponta a ponta
    para qualquer região e período sem alterar o código.
    """
    df_focos = carregar_focos_inpe(params)
    df_sisam = None
    if params.caminho_sisam and os.path.exists(params.caminho_sisam):
        df_sisam = carregar_sisam(params.caminho_sisam, params.data_inicio, params.data_fim)

    fatos, serie_diaria = calcular_metricas(df_focos, params, df_sisam)
    fatos["comparacao_anual"] = _comparar_ano_anterior(params, fatos["total_focos"])
    texto_md = gerar_texto_relatorio(fatos, realizador_llm=realizador_llm)

    caminhos: Dict[str, str] = {}
    slug = params.slug()
    pasta = Path(params.pasta_saida)

    png_path = (pasta / f"painel_{slug}.png") if salvar_arquivos else None
    fig = gerar_painel_grafico(df_focos, serie_diaria, fatos, caminho_png=str(png_path) if png_path else None)
    if not mostrar_grafico:
        plt.close(fig)

    html_str = gerar_html_relatorio(fatos, texto_md, caminho_png=str(png_path) if png_path else None)

    if salvar_arquivos:
        pasta.mkdir(parents=True, exist_ok=True)
        md_path = pasta / f"relatorio_{slug}.md"
        html_path = pasta / f"relatorio_{slug}.html"
        json_path = pasta / f"fatos_{slug}.json"

        md_path.write_text(texto_md, encoding="utf-8")
        html_path.write_text(html_str, encoding="utf-8")
        json_path.write_text(json.dumps(fatos, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        caminhos = {
            "markdown": str(md_path),
            "html": str(html_path),
            "json": str(json_path),
            "grafico": str(png_path),
        }

    return {
        "fatos": fatos,
        "relatorio_md": texto_md,
        "relatorio_html": html_str,
        "serie_diaria": serie_diaria,
        "df_focos": df_focos,
        "figura": fig,
        "caminhos": caminhos,
    }
