# Relatórios de focos de calor e qualidade do ar

O projeto analisa focos de calor registrados pelo INPE e, quando há dados disponíveis, compara esses registros com medições de MP₂.₅ do SISAM. A interface web permite escolher o arquivo, o período e uma ou mais regiões. Também é possível gerar relatórios pelo notebook.

## O que a análise apresenta

- Total de focos, dias com registros, pico diário e distribuição ao longo do período.
- Biomas e municípios com mais registros nas análises estaduais.
- Média, mediana, pico e dias acima da referência diária da OMS para MP₂.₅, quando há dados SISAM.
- Associação estatística entre focos e MP₂.₅. Essa associação não comprova que os focos causaram a concentração observada.
- Uma classificação automática de alerta: BAIXO, ATENÇÃO, ALTO ou CRÍTICO. Ela não substitui alertas oficiais nem orientação de saúde.

Os CSVs não são baixados pelo aplicativo. Use arquivos obtidos nos portais do [INPE](https://data.inpe.br/queimadas/) e do [SISAM](https://data.inpe.br/queimadas/sisam).

## Arquivos do projeto

```text
├── dados/                              # CSVs do INPE e do SISAM usados nas análises
├── saidas/                             # Relatórios, fatos, painéis e tabelas comparativas
├── src/relatorio_pln.py                # Leitura, análise e geração dos relatórios
├── app.py                              # Interface web em Streamlit
├── gerador_relatorio_focos_pln.ipynb   # Menus interativos para as análises de 2024
├── requirements.txt                    # Dependências do projeto
└── tests/test_frontend.py              # Testes da interface e do envio de arquivos
```

Em `dados/`, há arquivos de focos do Brasil para 2024 e 2025 e séries SISAM para alguns estados e municípios. A interface usa automaticamente as séries SISAM incluídas quando há correspondência de ano e região. Para outros locais, é possível enviar um arquivo SISAM durante a análise.

## Executar a interface web

Abra um terminal na pasta do projeto. No Windows, crie e prepare o ambiente virtual uma vez:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Inicie o aplicativo:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

O Streamlit mostrará no terminal o endereço local do aplicativo. Abra esse endereço no navegador.

1. Escolha usar os dados do projeto ou enviar um CSV de focos do INPE.
2. Selecione o ano, o período e se a análise será por estado ou município.
3. Marque uma ou mais regiões. Para municípios, é possível filtrar a lista por estado.
4. Se necessário, envie arquivos SISAM e associe cada um à região correspondente.
5. Clique em **Gerar relatórios**. Os relatórios aparecem na página e os arquivos são salvos em `saidas/`.

O CSV do INPE precisa ter colunas de data, estado e município. O CSV SISAM precisa conter uma data e uma concentração de MP₂.₅. Os arquivos enviados pela interface são usados durante a análise e não são guardados em `dados/`.

Para adicionar permanentemente um arquivo de focos anual à lista do aplicativo, coloque-o em `dados/` com o nome `focos_br_ref_ANO.csv`, substituindo `ANO` pelo ano correspondente. Os arquivos SISAM já reconhecidos pelo projeto são carregados automaticamente; outros podem ser enviados na tela.

Cada relatório individual é salvo em Markdown, HTML e JSON, acompanhado de um painel PNG. Quando são selecionadas várias regiões, a interface também cria uma tabela comparativa CSV. As informações da última análise continuam disponíveis na página enquanto os arquivos são baixados.

## Executar o notebook

O notebook oferece menus para analisar uma região ou comparar os estados Mato Grosso e Goiás e os municípios Goiânia e Cuiabá. Seus controles e dados de entrada estão configurados para 2024.

1. Instale as dependências conforme os comandos acima.
2. Abra `gerador_relatorio_focos_pln.ipynb` no Jupyter ou no VS Code.
3. Selecione como kernel o Python do ambiente `.venv`.
4. Execute as células de cima para baixo e use os menus e calendários exibidos na última célula.

Os relatórios individuais e as tabelas comparativas do notebook são salvos em `saidas/`.

## Executar os testes

Com o ambiente virtual preparado, rode na pasta do projeto:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Os testes cobrem a seleção de regiões, o envio de arquivos do INPE e do SISAM, a geração de relatórios e tabelas e a manutenção dos resultados na interface.
