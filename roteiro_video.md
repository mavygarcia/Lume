# Roteiro para apresentar e testar o aplicativo

## Antes de gravar

1. Abra a pasta do projeto no VS Code.
2. No terminal, execute os testes automatizados:

   ```powershell
   .\.venv\Scripts\python.exe -m unittest discover -s tests -v
   ```

3. Confirme que aparece `OK` ao final.
4. Inicie o aplicativo:

   ```powershell
   .\.venv\Scripts\python.exe -m streamlit run app.py
   ```

5. Prepare os arquivos de demonstração que já estão em `dados/`:
   - `focos_br_ref_2024.csv`
   - `sisam_mato_grosso_2024.csv`
   - Os demais arquivos SISAM de 2024, caso queira mostrar a comparação municipal.
6. Abra o endereço local mostrado no terminal, normalmente `http://localhost:8501`.

> Grave a tela depois que a página carregar completamente. Os testes usam dados pequenos de exemplo; na demonstração, escolha os arquivos reais da pasta `dados/`.

## Texto para falar durante o vídeo

### 1. Apresentação

“Olá! Neste vídeo vou apresentar um aplicativo que transforma arquivos de focos de calor do INPE em relatórios mais fáceis de entender. Também é possível incluir dados de qualidade do ar do SISAM, quando existe um arquivo correspondente à região.

O objetivo é ajudar a responder perguntas como: quantos focos foram registrados, em que período, em quais estados ou municípios e, quando há dados disponíveis, como estava o MP dois vírgula cinco.”

### 2. Mostrar a tela inicial

“Esta é a tela inicial do aplicativo. A interface tem as cores azul e amarelo inspiradas na identidade visual do INPE.

Na barra lateral, posso usar os arquivos que já estão no projeto ou enviar um novo arquivo CSV de focos do INPE. Vou escolher enviar um arquivo para demonstrar essa opção.”

**Ação:** Na barra lateral, selecione **Enviar CSV do INPE** e escolha `dados/focos_br_ref_2024.csv`.

“Depois que o arquivo é carregado, o aplicativo identifica o ano e monta as opções de estados e municípios a partir dos próprios dados. O CSV precisa ser um arquivo de texto no formato CSV, com colunas de data, estado e município; PDF ou Word não são aceitos.”

### 3. Selecionar estado e período

“Agora vou escolher o ano de 2024, selecionar a análise por estados e informar o período. Posso marcar mais de um estado. Isso permite comparar Mato Grosso e Goiás usando a mesma execução, sem alterar o código.”

**Ação:** Selecione **Estados**, escolha Mato Grosso e Goiás e mantenha o período de 1º de janeiro a 31 de dezembro de 2024.

### 4. Incluir os dados de qualidade do ar

“Os arquivos SISAM já reconhecidos pelo projeto são associados automaticamente. Também posso enviar arquivos do SISAM pela tela. Nesse caso, preciso escolher a qual região cada arquivo realmente pertence. Essa associação é importante porque o CSV de qualidade do ar não deve ser confundido com o CSV de focos.”

**Ação:** Envie `dados/sisam_mato_grosso_2024.csv` e associe-o a Mato Grosso. O arquivo de Goiás, se não for enviado, será usado automaticamente pelo aplicativo.

“O CSV do SISAM precisa conter uma coluna de data e outra com a concentração de MP dois vírgula cinco. O aplicativo filtra as medições pelo período escolhido. Se não houver um arquivo de ar correspondente, ele ainda gera o relatório de focos e informa que não há dados de MP dois vírgula cinco para aquela região.”

### 5. Gerar e interpretar a comparação estadual

**Ação:** Clique em **Gerar relatórios** e aguarde o processamento.

“O aplicativo gera um relatório individual para cada estado e mostra uma tabela comparativa. Na execução com os arquivos de 2024 deste projeto, aparecem cerca de 50.551 focos em Mato Grosso e 6.362 em Goiás. Os resultados podem variar se os arquivos usados forem diferentes.

Também são salvos arquivos de relatório, fatos calculados e gráficos na pasta ‘saidas’. A tabela comparativa pode ser baixada em CSV. Baixar o arquivo não deve apagar os resultados que estão na tela.”

### 6. Comparar municípios sem editar células

“Agora vou trocar o tipo de análise para municípios. Posso filtrar a lista por estado e escolher mais de um município. O nome do estado aparece junto com o município para evitar confusão quando cidades têm nomes iguais.”

**Ação:** Selecione **Municípios**, filtre por Goiás e Mato Grosso, escolha Goiânia e Cuiabá e clique em **Gerar relatórios**.

“O mesmo aplicativo executa o mesmo processo para as duas cidades. Nos arquivos deste projeto, a comparação de 2024 registra 50 focos em Goiânia e 607 em Cuiabá. Também aparecem as estatísticas de MP dois vírgula cinco porque há arquivos SISAM municipais para essas cidades.”

### 7. Explicar o que a análise não afirma

“Os dados de focos e de qualidade do ar são comparados para descrever o período. Uma correlação entre eles não prova que os focos causaram uma concentração específica de poluentes. Além disso, valores extremos de qualidade do ar devem ser conferidos na fonte SISAM antes de orientar decisões.”

### 8. Encerramento

“Resumindo: a pessoa escolhe ou envia um CSV do INPE, seleciona ano, período e regiões nos menus, pode associar arquivos SISAM e gera os relatórios sem editar células ou código. Os arquivos ficam disponíveis na pasta ‘saidas’.

Assim, a análise pode ser repetida para outras regiões que estejam no CSV, e os resultados mudam conforme os parâmetros escolhidos. Obrigada por assistir.”

## Checklist rápido durante a demonstração

- [ ] Os testes automatizados terminaram com `OK`.
- [ ] O aplicativo abriu no navegador e a barra lateral está visível.
- [ ] O arquivo de focos selecionado é realmente CSV do INPE.
- [ ] O ano mostrado corresponde às datas do arquivo.
- [ ] Cada arquivo SISAM foi associado à sua região correta.
- [ ] As datas inicial e final estão no período que quero demonstrar.
- [ ] Cliquei em **Gerar relatórios** e esperei o processamento terminar.
- [ ] Mostrei a tabela, pelo menos um relatório e o download.
- [ ] Expliquei que correlação não comprova causalidade.
