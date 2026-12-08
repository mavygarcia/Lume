from __future__ import annotations

from io import BytesIO
import os
import re
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st


PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "dados"
OUTPUT_DIR = Path(os.environ.get("FOCOS_OUTPUT_DIR", PROJECT_ROOT / "saidas")).resolve()
SOURCE_DIR = PROJECT_ROOT / "src"

if str(SOURCE_DIR) not in sys.path:
    sys.path.insert(0, str(SOURCE_DIR))

from relatorio_pln import ParametrosRelatorio, executar_pipeline_relatorio, normalizar_texto


def _sisam_key(
    year: int, region_type: str, region: str, state: str | None = None
) -> tuple[int, str, str, str]:
    return (
        year,
        region_type,
        normalizar_texto(region),
        normalizar_texto(state or ""),
    )


SISAM_FILES = {
    _sisam_key(2024, "estado", "MATO GROSSO"): DATA_DIR / "sisam_mato_grosso_2024.csv",
    _sisam_key(2024, "estado", "GOIÁS"): DATA_DIR / "sisam_goias_2024.csv",
    _sisam_key(2024, "municipio", "GOIÂNIA", "GOIÁS"): DATA_DIR / "sisam_goiania_2024.csv",
    _sisam_key(2024, "municipio", "CUIABÁ", "MATO GROSSO"): DATA_DIR / "sisam_cuiaba_2024.csv",
    _sisam_key(2025, "estado", "MATO GROSSO"): DATA_DIR / "sisam_mato_grosso_2025.csv",
    _sisam_key(2025, "municipio", "BRASÍLIA", "DISTRITO FEDERAL"): DATA_DIR
    / "sisam_brasilia_2025.csv",
}


def apply_inpe_palette() -> None:
    st.markdown(
        """
        <style>
        :root {
            --inpe-navy: #071D41;
            --inpe-blue: #1351B4;
            --inpe-blue-hover: #0B3D91;
            --inpe-sky: #EAF1F8;
            --inpe-gold: #FFCD07;
            --inpe-ink: #102A43;
        }

        [data-testid="stAppViewContainer"] {
            background: linear-gradient(180deg, #F5F8FC 0%, #FFFFFF 32rem);
            color: var(--inpe-ink);
        }

        [data-testid="stHeader"] {
            background: transparent;
        }

        [data-testid="stSidebar"] {
            background-color: var(--inpe-sky);
        }

        [data-testid="stSidebar"] > div:first-child {
            border-right: 1px solid #D4E1EE;
        }

        h1, h2, h3 {
            color: var(--inpe-navy);
        }

        .inpe-hero {
            background: linear-gradient(115deg, var(--inpe-navy), var(--inpe-blue));
            border-bottom: 5px solid var(--inpe-gold);
            border-radius: 16px;
            color: #FFFFFF;
            margin: 0.4rem 0 1.4rem 0;
            padding: 1.5rem 1.8rem;
        }

        .inpe-hero .eyebrow {
            color: var(--inpe-gold);
            font-size: 0.78rem;
            font-weight: 700;
            letter-spacing: 0.12em;
            margin-bottom: 0.45rem;
            text-transform: uppercase;
        }

        .inpe-hero h1 {
            color: #FFFFFF;
            font-size: 2rem;
            margin: 0;
        }

        .inpe-hero p {
            color: #EAF3FF;
            font-size: 1rem;
            margin: 0.55rem 0 0 0;
        }

        [data-testid="stSidebar"] h2,
        [data-testid="stSidebar"] h3 {
            color: var(--inpe-navy);
        }

        [data-testid="stButton"] button[kind="primary"] {
            background: var(--inpe-blue);
            border: 1px solid var(--inpe-blue);
            border-radius: 9px;
            color: #FFFFFF;
            font-weight: 700;
            transition: background-color 120ms ease, border-color 120ms ease;
        }

        [data-testid="stButton"] button[kind="primary"]:hover {
            background: var(--inpe-blue-hover);
            border-color: var(--inpe-blue-hover);
            color: #FFFFFF;
        }

        [data-testid="stDownloadButton"] button {
            background: #FFFFFF;
            border: 1px solid var(--inpe-blue);
            border-radius: 9px;
            color: var(--inpe-blue);
            font-weight: 600;
        }

        [data-testid="stDownloadButton"] button:hover {
            background: #FFF9DF;
            border-color: #C79D00;
            color: var(--inpe-navy);
        }

        [data-testid="stAlert"] {
            border-left: 4px solid var(--inpe-blue);
            border-radius: 8px;
        }

        [data-testid="stExpander"] {
            background: #FFFFFF;
            border: 1px solid #D8E3EF;
            border-radius: 10px;
        }

        [data-testid="stDataFrame"] {
            border: 1px solid #D8E3EF;
            border-radius: 10px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def available_years() -> list[int]:
    years = []
    for path in DATA_DIR.glob("focos_br_ref_*.csv"):
        match = re.fullmatch(r"focos_br_ref_(\d{4})", path.stem)
        if match:
            years.append(int(match.group(1)))
    return sorted(years)


@st.cache_data(show_spinner=False)
def load_region_catalog(csv_path: str, modified_at: float) -> tuple[list[str], list[tuple[str, str]]]:
    del modified_at
    data = pd.read_csv(
        csv_path,
        usecols=["estado", "municipio"],
        dtype="string",
        low_memory=False,
    )
    states = sorted(data["estado"].dropna().str.strip().unique().tolist())
    city_pairs = (
        data[["municipio", "estado"]]
        .dropna()
        .astype(str)
        .apply(lambda column: column.str.strip())
        .drop_duplicates()
    )
    municipalities = sorted(
        set(zip(city_pairs["municipio"], city_pairs["estado"])),
        key=lambda pair: (normalizar_texto(pair[1]), normalizar_texto(pair[0])),
    )
    return states, municipalities


@st.cache_data(show_spinner=False)
def load_uploaded_focus_catalog(
    file_content: bytes,
) -> dict[int, tuple[list[str], list[tuple[str, str]]]]:
    try:
        headers = pd.read_csv(BytesIO(file_content), nrows=0)
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError) as error:
        raise ValueError("Não foi possível ler o CSV do INPE. Confira o formato e a codificação.") from error

    columns = {str(column).strip().lower(): column for column in headers.columns}
    date_column = next(
        (columns[name] for name in ("data_pas", "datahora", "data_hora_gmt", "data") if name in columns),
        None,
    )
    required = ("estado", "municipio")
    missing = [name for name in required if name not in columns]
    if date_column is None or missing:
        missing_fields = missing + (["data"] if date_column is None else [])
        raise ValueError(
            "O CSV precisa conter estado, municipio e uma coluna de data "
            f"(por exemplo, data_pas). Campos ausentes: {', '.join(missing_fields)}."
        )

    state_column = columns["estado"]
    municipality_column = columns["municipio"]
    try:
        data = pd.read_csv(
            BytesIO(file_content),
            usecols=[date_column, state_column, municipality_column],
            dtype="string",
            low_memory=False,
        )
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError) as error:
        raise ValueError("Não foi possível ler os registros do CSV do INPE.") from error

    data = data.rename(
        columns={
            date_column: "data",
            state_column: "estado",
            municipality_column: "municipio",
        }
    )
    data["ano"] = pd.to_datetime(data["data"], errors="coerce").dt.year
    data = data.dropna(subset=["ano", "estado", "municipio"]).copy()
    if data.empty:
        raise ValueError("O CSV não contém datas, estados e municípios válidos.")

    data["ano"] = data["ano"].astype(int)
    data["estado"] = data["estado"].str.strip()
    data["municipio"] = data["municipio"].str.strip()
    catalog: dict[int, tuple[list[str], list[tuple[str, str]]]] = {}
    for year, year_data in data.groupby("ano"):
        states = sorted(year_data["estado"].dropna().unique().tolist())
        pairs = (
            year_data[["municipio", "estado"]]
            .dropna()
            .drop_duplicates()
        )
        municipalities = sorted(
            set(zip(pairs["municipio"], pairs["estado"])),
            key=lambda pair: (normalizar_texto(pair[1]), normalizar_texto(pair[0])),
        )
        catalog[int(year)] = (states, municipalities)
    return catalog


def summary_row(result: dict[str, Any]) -> dict[str, Any]:
    facts = result["fatos"]
    air = facts.get("qualidade_ar")
    return {
        "Região": facts["regiao"],
        "Escala": facts["tipo_regiao"],
        "Total de focos": facts["total_focos"],
        "Dias com focos": facts["dias_com_fogo"],
        "Dia de pico": facts["dia_pico"],
        "MP₂.₅ médio (µg/m³)": round(air["mp_medio"], 2) if air else None,
        "Dias acima de 15 µg/m³": air["dias_acima_oms"] if air else None,
        "MP₂.₅ máximo (µg/m³)": round(air["mp_max"], 2) if air else None,
    }


def generate_region_reports(
    selections: list[tuple[str, str | None]],
    level: str,
    selected_year: int,
    start_date: date,
    end_date: date,
    focus_path: Path | None,
    uploaded_focus_content: bytes | None,
    uploaded_sisam_by_region: dict[tuple[str, str | None], Any],
    progress: Any,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="inpe_reports_") as temporary_directory:
        temporary_dir = Path(temporary_directory)
        if uploaded_focus_content is not None:
            focus_path_for_reports = temporary_dir / "focos_inpe.csv"
            focus_path_for_reports.write_bytes(uploaded_focus_content)
        elif focus_path is not None:
            focus_path_for_reports = focus_path
        else:
            raise ValueError("Selecione um arquivo de focos do INPE antes de gerar relatórios.")

        for index, (region, state) in enumerate(selections, start=1):
            region_type = "estado" if level == "Estados" else "municipio"
            sisam_key = _sisam_key(selected_year, region_type, region, state)
            sisam_path = SISAM_FILES.get(sisam_key)
            if sisam_path is not None and not sisam_path.is_file():
                sisam_path = None

            uploaded_sisam = uploaded_sisam_by_region.get((region, state))
            if uploaded_sisam is not None:
                sisam_path = temporary_dir / f"sisam_{index}.csv"
                sisam_path.write_bytes(uploaded_sisam.getvalue())

            display_name = f"{region} ({state})" if state else region
            params = ParametrosRelatorio(
                regiao=region,
                tipo_regiao=region_type,
                uf_filtro=state,
                nome_exibicao=display_name,
                data_inicio=start_date.isoformat(),
                data_fim=end_date.isoformat(),
                caminho_focos=str(focus_path_for_reports),
                caminho_sisam=str(sisam_path) if sisam_path else None,
                pasta_saida=str(OUTPUT_DIR),
            )

            progress.progress(
                (index - 1) / len(selections),
                text=f"Gerando relatório {index} de {len(selections)}: {display_name}",
            )
            with st.spinner(f"Analisando {display_name}..."):
                result = executar_pipeline_relatorio(
                    params,
                    salvar_arquivos=True,
                    mostrar_grafico=False,
                )
            results.append(
                {
                    "fatos": result["fatos"],
                    "relatorio_md": result["relatorio_md"],
                    "caminhos": result["caminhos"],
                }
            )
            progress.progress(
                index / len(selections),
                text=f"Concluído: {display_name}",
            )
    return results


def main() -> None:
    st.set_page_config(
        page_title="Relatórios de focos de calor",
        page_icon="🔥",
        layout="wide",
    )
    apply_inpe_palette()
    st.markdown(
        """
        <section class="inpe-hero">
            <div class="eyebrow">Dados INPE + SISAM</div>
            <h1>Relatórios de focos de calor</h1>
            <p>Compare regiões e períodos com uma análise clara para apoiar decisões.</p>
        </section>
        """,
        unsafe_allow_html=True,
    )
    st.markdown(
        "Use os CSVs já incluídos ou envie novos dados do INPE. Compare "
        "**quantos estados ou municípios quiser** entre os que aparecem no arquivo "
        "selecionado; cada região gera seu próprio relatório."
    )

    local_years = available_years()
    uploaded_focus_content: bytes | None = None
    focus_path: Path | None = None
    with st.sidebar:
        st.header("Configurar análise")
        focus_source = st.radio(
            "Arquivo de focos do INPE",
            ["Usar dados do projeto", "Enviar CSV do INPE"],
        )
        if focus_source == "Usar dados do projeto":
            if not local_years:
                st.error(f"Nenhum CSV de focos foi encontrado em `{DATA_DIR}`.")
                return
            selected_year = st.selectbox(
                "Ano dos focos",
                local_years,
                index=local_years.index(2024) if 2024 in local_years else 0,
            )
            focus_path = DATA_DIR / f"focos_br_ref_{selected_year}.csv"
            states, municipality_pairs = load_region_catalog(
                str(focus_path),
                focus_path.stat().st_mtime,
            )
        else:
            uploaded_focus = st.file_uploader(
                "Arquivo CSV de focos do INPE",
                type=["csv"],
                accept_multiple_files=False,
                help="Envie o CSV do INPE com colunas de data, estado e município.",
                key="uploaded_focus_file",
            )
            if uploaded_focus is None:
                st.info("Envie um CSV de focos do INPE para carregar as regiões.")
                return
            uploaded_focus_content = uploaded_focus.getvalue()
            try:
                uploaded_catalog = load_uploaded_focus_catalog(uploaded_focus_content)
            except ValueError as error:
                st.error(str(error))
                return
            uploaded_years = sorted(uploaded_catalog)
            selected_year = st.selectbox("Ano encontrado no CSV", uploaded_years)
            states, municipality_pairs = uploaded_catalog[selected_year]

        level = st.radio("O que deseja comparar?", ["Estados", "Municípios"])

        start_default = date(selected_year, 1, 1)
        end_default = date(selected_year, 12, 31)
        selected_period = st.date_input(
            "Período",
            value=(start_default, end_default),
            min_value=start_default,
            max_value=end_default,
            format="DD/MM/YYYY",
            key=f"analysis_period_{focus_source}_{selected_year}",
        )

        selections: list[tuple[str, str | None]]
        if level == "Estados":
            chosen_states = st.multiselect(
                "Selecione um ou mais estados",
                options=states,
                help="A lista vem dos estados presentes no CSV anual do INPE.",
            )
            selections = [(state, None) for state in chosen_states]
        else:
            state_filter = st.multiselect(
                "Filtrar municípios por estado (opcional)",
                options=states,
                help="Deixe vazio para pesquisar municípios de todos os estados.",
            )
            candidates = [
                pair for pair in municipality_pairs if not state_filter or pair[1] in state_filter
            ]
            municipality_labels = {
                f"{municipality} — {state}": (municipality, state)
                for municipality, state in candidates
            }
            chosen_labels = st.multiselect(
                "Selecione um ou mais municípios",
                options=list(municipality_labels),
                help="O estado aparece ao lado do município para diferenciar nomes repetidos.",
            )
            selections = [municipality_labels[label] for label in chosen_labels]

        selection_labels = {
            (f"{region} — {state}" if state else f"{region} (estado)"): (region, state)
            for region, state in selections
        }
        uploaded_sisam_files = st.file_uploader(
            "Adicionar CSVs do SISAM (opcional)",
            type=["csv"],
            accept_multiple_files=True,
            help="Envie um arquivo por região. O conteúdo é usado nesta análise e não é copiado para dados/.",
        )
        st.caption(
            "O CSV deve conter data e concentração de MP₂.₅. Associe cada arquivo ao local "
            "selecionado; ele será usado nesta execução, sem ser guardado permanentemente."
        )
        uploaded_sisam_by_region: dict[tuple[str, str | None], Any] = {}
        duplicate_upload_targets: set[tuple[str, str | None]] = set()
        if uploaded_sisam_files and not selection_labels:
            st.info("Selecione primeiro as regiões para associar os arquivos SISAM.")
        elif uploaded_sisam_files:
            for index, uploaded_file in enumerate(uploaded_sisam_files):
                mapping_label = st.selectbox(
                    f"Este arquivo pertence a qual região? — {uploaded_file.name}",
                    options=list(selection_labels),
                    index=None,
                    placeholder="Selecione a região",
                    key=f"sisam_mapping_{selected_year}_{index}_{uploaded_file.name}",
                )
                if mapping_label is None:
                    continue
                target = selection_labels[mapping_label]
                if target in uploaded_sisam_by_region:
                    duplicate_upload_targets.add(target)
                else:
                    uploaded_sisam_by_region[target] = uploaded_file
            if duplicate_upload_targets:
                st.error("Associe no máximo um arquivo SISAM a cada região.")
            if len(uploaded_sisam_by_region) < len(uploaded_sisam_files):
                st.caption("Associe todos os arquivos enviados antes de gerar os relatórios.")

        generate = st.button("Gerar relatórios", type="primary", width="stretch")

    st.info(
        "A seleção pode conter várias regiões. Quanto mais opções, mais tempo a geração "
        "pode levar. Escolha um CSV de focos do projeto ou envie um do INPE. Arquivos "
        "SISAM conhecidos são usados automaticamente; outros podem ser enviados e "
        "associados à região selecionada."
    )

    if generate:
        if not selections:
            st.warning("Selecione pelo menos uma região na barra lateral.")
            return
        if not isinstance(selected_period, (tuple, list)) or len(selected_period) != 2:
            st.warning("Selecione uma data inicial e uma data final.")
            return

        start_date, end_date = selected_period
        if start_date > end_date:
            st.warning("A data inicial precisa ser anterior ou igual à data final.")
            return
        if duplicate_upload_targets:
            st.warning("Corrija as associações duplicadas dos arquivos SISAM.")
            return
        if uploaded_sisam_files and len(uploaded_sisam_by_region) < len(uploaded_sisam_files):
            st.warning("Associe todos os arquivos SISAM enviados a uma região.")
            return

        progress = st.progress(0, text="Preparando relatórios...")
        results = generate_region_reports(
            selections=selections,
            level=level,
            selected_year=selected_year,
            start_date=start_date,
            end_date=end_date,
            focus_path=focus_path,
            uploaded_focus_content=uploaded_focus_content,
            uploaded_sisam_by_region=uploaded_sisam_by_region,
            progress=progress,
        )
        progress.empty()

        comparison_path = None
        if len(results) > 1:
            comparison = pd.DataFrame([summary_row(result) for result in results])
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            comparison_path = OUTPUT_DIR / (
                f"comparativo_{selected_year}_{level.lower()}_"
                f"{start_date.isoformat()}_a_{end_date.isoformat()}.csv"
            )
            comparison.to_csv(comparison_path, index=False, encoding="utf-8-sig")

        st.session_state["last_analysis"] = {
            "year": selected_year,
            "level": level,
            "start_date": start_date,
            "end_date": end_date,
            "results": results,
            "comparison_path": str(comparison_path) if comparison_path else None,
        }

    last_analysis = st.session_state.get("last_analysis")
    if last_analysis is None:
        st.subheader("Como usar")
        st.write(
            "1. Escolha os dados de focos do projeto ou envie um CSV do INPE.\n"
            "2. Escolha o ano, as datas e Estados ou Municípios.\n"
            "3. Se desejar, envie CSVs do SISAM e associe-os às regiões.\n"
            "4. Marque as regiões e clique em **Gerar relatórios**."
        )
        st.caption(
            "As comparações de qualidade do ar são mais adequadas entre regiões da mesma "
            "escala. Associação estatística não prova causalidade."
        )
        return

    results = last_analysis["results"]
    start_date = last_analysis["start_date"]
    end_date = last_analysis["end_date"]
    st.success(f"{len(results)} relatório(s) gerado(s). Arquivos salvos em `saidas/`.")
    st.caption(
        f"Última análise: {last_analysis['level']} — {last_analysis['year']} — "
        f"{start_date.strftime('%d/%m/%Y')} a {end_date.strftime('%d/%m/%Y')}."
    )
    if len(results) > 1:
        comparison = pd.DataFrame([summary_row(result) for result in results])
        st.subheader("Comparação das regiões selecionadas")
        st.dataframe(comparison, width="stretch", hide_index=True)
        comparison_path = last_analysis["comparison_path"]
        if comparison_path and Path(comparison_path).is_file():
            path = Path(comparison_path)
            st.download_button(
                "Baixar tabela comparativa (CSV)",
                data=path.read_bytes(),
                file_name=path.name,
                mime="text/csv",
                on_click="ignore",
            )
            st.caption(f"Tabela salva em `{path}`.")

    for result in results:
        facts = result["fatos"]
        report_name = facts.get("regiao", "Região analisada")
        with st.expander(f"Relatório: {report_name}", expanded=len(results) == 1):
            st.markdown(result["relatorio_md"])
            report_path = result["caminhos"].get("markdown")
            if report_path and Path(report_path).is_file():
                st.download_button(
                    "Baixar este relatório (Markdown)",
                    data=Path(report_path).read_bytes(),
                    file_name=Path(report_path).name,
                    mime="text/markdown",
                    key=f"download_{Path(report_path).name}",
                    on_click="ignore",
                )
            chart_path = result["caminhos"].get("grafico")
            if chart_path and Path(chart_path).is_file():
                st.image(chart_path, caption=f"Painel — {report_name}", width="stretch")
            if not facts.get("qualidade_ar"):
                st.caption(
                    "Não há dados de MP₂.₅ para esta análise; o relatório contém "
                    "a análise dos focos do INPE."
                )


if __name__ == "__main__":
    main()
