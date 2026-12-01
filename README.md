# Cajueiro e Clima em Moçambique — site

Site estático (HTML, CSS e JavaScript simples, com Chart.js). Não precisa de servidor para
mostrar a página; só o script de atualização corre em Python.

## Estrutura

```
site-cajueiro/
├── index.html               página principal
├── css/style.css            estilos
├── js/app.js                gráficos, tabelas e simulador
├── data/associacoes.json    dados que o site lê (gerado pelo script)
├── scripts/atualizar_dados.py  descarrega clima, calcula associações e escreve o JSON
└── dados/
    ├── producao_fao_nacional.csv   (fornecer) colunas: ano, produtividade_kg_ha
    └── cache/                      cache do clima descarregado
```

## Ver o site localmente

```bash
cd site-cajueiro
python -m http.server 8000
```

Abra http://localhost:8000 no navegador.

## Atualizar os dados

```bash
pip install pandas numpy requests
python scripts/atualizar_dados.py --inicio 1961
```

O script:
1. descarrega o clima ERA5 (via Open-Meteo) para as capitais provinciais, com média ponderada pelo peso de produção;
2. agrega por fase fenológica (fases só contam quando estão completas);
3. calcula a associação com a produtividade (desvio face à tendência) com teste de permutação e correção de Holm;
4. escreve `data/associacoes.json`.

Para atualizar periodicamente, use cron (por exemplo, dia 1 de cada mês às 03:00):

```
0 3 1 * * cd /caminho/site-cajueiro && python scripts/atualizar_dados.py >> log.txt 2>&1
```

Frequência sugerida: mensal para acompanhar a época atual; trimestral se preferir,
alinhada com o início e o fim de cada fase.

## Publicar

É só uma pasta estática. Opções gratuitas: GitHub Pages, Netlify ou Vercel (arrastar a pasta).
Se o site for público, lembre-se de que a pasta `data/` fica visível para qualquer visitante.

## Pontos a validar antes de divulgar

- **Modelo do estudo:** o script faz uma análise exploratória por fase e variável. O modelo final da monografia
  (LASSO com variáveis escolhidas, humidade do solo fixa, El Niño/IOD como condições) deve ser exportado para
  o mesmo JSON, para que o site mostre exatamente os resultados validados.
- **Estado das associações:** o site indica como exploratórias as associações sem robustez. Só
  marque como "Robusta" quando o teste de permutação e a validação fora da amostra o confirmarem.
- **Clima:** o ERA5 do Open-Meteo é uma reanálise em grelha, não estações meteorológicas. Compare com os dados
  usados na monografia antes de publicar valores.
- **Linguagem:** o site usa "associação" e "cenário", nunca "previsão". Mantenha esse rigor no texto.
