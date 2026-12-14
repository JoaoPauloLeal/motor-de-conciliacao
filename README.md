# Conciliação de dados • Python e SQL

Em uma migração, dois registros de mesmo valor podem esconder um crédito extra e outro ausente. Este laboratório compara por identificador, em centavos, com trilha de alterações e quarentena de linhas inválidas.

## Reproduzir em Python 3.12

```sh
python -m venv .venv
# PowerShell: .venv\Scripts\Activate.ps1
# Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
python conciliar.py exemplo/origem.csv exemplo/destino.json
python -m pytest -q
```

O exemplo usa dados fictícios. O saldo é destino menos origem.

| Chave | Decisão | Diferença |
| --- | --- | ---: |
| F-101 | Valores iguais | R$ 0,00 |
| F-102 | Crédito divergente | −R$ 27,00 |
| F-103 | Ausente no destino | −R$ 62,50 |
| F-106 | Extra no destino | +R$ 27,00 |

As duas linhas F-104 e a F-105 vão para quarentena. A duplicidade em uma origem bloqueia a chave nos dois lados. O relatório mostra saldo de **−R$ 62,50**. Rode novamente e confira zero mudanças no histórico.

```mermaid
flowchart LR
  CSV --> Validar
  JSON --> Validar
  Parquet --> Validar
  SQL --> Validar
  Validar --> Quarentena
  Validar --> Comparar --> SQLite
  Comparar --> Resultado --> S3
```

## Contrato de entrada e saída

Cada retrato completo tem colunas `id` e `valor`. Use identificadores textuais e valores sem separador de milhar. Campos decimais admitem ponto ou vírgula e até duas casas. Os registros de saída carregam centavos inteiros. Cada pasta de saída é identificada pelo SHA-256 do resultado normalizado. Em `resultado/historico.db`, consulte `SELECT seq,id,antes,depois FROM mudanca ORDER BY seq`.

A leitura é integral, em memória. A gravação em SQLite é incremental e transacional. Use uma pasta de saída distinta por conjunto de dados. O teste sintético cobre 10 mil registros com a ordem invertida. Para volumes maiores, faria a comparação por partições e usaria área temporária antes de publicar os arquivos.

## Adaptadores opcionais

Como destino, informe `postgres` ou `sqlserver` com acesso de leitura à visão `vw_conciliacao(id, valor)` e uma conexão em `CONCILIACAO_DSN`. Para SQL Server é necessário um driver ODBC local. Use dados fictícios.

O envio remoto só ocorre com `--bucket`. O adaptador usa a configuração padrão do boto3 e aceita `S3_ENDPOINT` para um servidor S3 local. Apenas as linhas conciliadas e o resumo são enviados. Os testes dos adaptadores usam clientes simulados. A execução local padrão não requer conta cloud.

[Portfólio de João Paulo Leal](https://joaopauloleal.github.io/) · Projeto demonstrativo desenvolvido com assistência de IA.
