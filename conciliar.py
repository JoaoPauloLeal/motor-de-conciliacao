"""Compara dois retratos completos e mantém o histórico local de alterações."""

import argparse
import csv
import hashlib
import json
import os
import re
import sqlite3
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


def ler(arquivo: Path):
    tipo = arquivo.suffix.lower()
    if tipo == ".parquet":
        return pq.read_table(arquivo).to_pylist()
    with arquivo.open(encoding="utf-8-sig", newline="") as entrada:
        if tipo == ".csv":
            return list(csv.DictReader(entrada, strict=True))
        if tipo == ".json":
            linhas = json.load(entrada, parse_float=Decimal)
            if isinstance(linhas, list):
                return linhas
    raise ValueError("Use CSV com cabeçalho, uma lista JSON ou Parquet.")


def extrair(banco, conexao):
    """Consulta fixa em uma visão fornecida pelo operador, com acesso de leitura."""
    if banco == "postgres":
        import psycopg

        cliente = psycopg.connect(conexao)
    elif banco == "sqlserver":
        import pyodbc

        cliente = pyodbc.connect(conexao, timeout=10)
    else:
        raise ValueError("Banco desconhecido")
    try:
        with cliente.cursor() as cur:
            cur.execute("SELECT id, valor FROM vw_conciliacao")
            return [{"id": str(k), "valor": v} for k, v in cur]
    finally:
        cliente.close()


def centavos(valor):
    s = str(valor).strip()
    if not re.fullmatch(r"-?\d{1,13}([.,]\d{1,2})?", s):
        raise ValueError("Valor inválido")
    return int(Decimal(s.replace(",", ".")) * 100)


def normalizar(linhas, lado, erros):
    chaves = [
        str(r.get("id") or "").strip() if isinstance(r, dict) else "" for r in linhas
    ]
    contagem = Counter(chaves)
    validos = {}
    for n, (r, chave) in enumerate(zip(linhas, chaves), 1):
        motivo = None
        if not re.fullmatch(r"[\w-]{1,64}", chave):
            motivo = "ID_INVALIDO"
        elif contagem[chave] > 1:
            motivo = "DUPLICADO"
        elif None in r:
            motivo = "COLUNAS_EXCEDENTES"
        else:
            try:
                validos[chave] = centavos(r.get("valor"))
            except ValueError:
                motivo = "VALOR_INVALIDO"
        if motivo:
            erros.append(dict(lado=lado, registro=n, id=chave, motivo=motivo))
    return validos


def comparar(origem, destino):
    erros = []
    a = normalizar(origem, "origem", erros)
    b = normalizar(destino, "destino", erros)
    bloqueados = {item["id"] for item in erros}
    saida = []
    for chave in sorted((a.keys() | b.keys()) - bloqueados):
        if chave not in a:
            estado = "EXTRA"
        elif chave not in b:
            estado = "AUSENTE"
        elif a[chave] != b[chave]:
            estado = "DIVERGENTE"
        else:
            estado = "OK"
        saida.append(
            dict(
                id=chave,
                origem=a.get(chave),
                destino=b.get(chave),
                diferenca=b.get(chave, 0) - a.get(chave, 0),
                estado=estado,
            )
        )
    return saida, erros


ESQUEMA = pa.schema(
    [
        ("id", pa.string()),
        ("origem", pa.int64()),
        ("destino", pa.int64()),
        ("diferenca", pa.int64()),
        ("estado", pa.string()),
    ]
)


def publicar(pasta, bucket, cliente=None):
    if cliente is None:
        import boto3

        cliente = boto3.client("s3", endpoint_url=os.getenv("S3_ENDPOINT") or None)
    for nome in ("linhas.parquet", "resumo.json"):
        cliente.upload_file(
            str(pasta / nome), bucket, f"conciliacao/{pasta.name}/{nome}"
        )


def executar(origem, destino, pasta):
    linhas, erros = comparar(origem, destino)

    def serializar(obj):
        return json.dumps(obj, sort_keys=True, ensure_ascii=False)

    lote = hashlib.sha256(serializar([linhas, erros]).encode()).hexdigest()
    diretorio = pasta / lote
    diretorio.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(pasta / "historico.db", timeout=15)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS atual (id TEXT PRIMARY KEY, dados TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS mudanca (seq INTEGER PRIMARY KEY, lote TEXT, id TEXT, antes TEXT, depois TEXT)"
            )
            anterior = dict(db.execute("SELECT id,dados FROM atual"))
            novo = {r["id"]: serializar(r) for r in linhas}
            mudancas = 0
            for k in sorted(anterior.keys() | novo.keys()):
                if anterior.get(k) == novo.get(k):
                    continue
                db.execute(
                    "INSERT INTO mudanca(lote,id,antes,depois) VALUES (?,?,?,?)",
                    (lote, k, anterior.get(k), novo.get(k)),
                )
                if k in novo:
                    db.execute(
                        "INSERT OR REPLACE INTO atual VALUES (?,?)", (k, novo[k])
                    )
                else:
                    db.execute("DELETE FROM atual WHERE id=?", (k,))
                mudancas += 1
            resumo = dict(
                lote=lote,
                contagem=dict(Counter(r["estado"] for r in linhas)),
                quarentena=len(erros),
                saldo_centavos=sum(r["diferenca"] for r in linhas),
            )
            pq.write_table(
                pa.Table.from_pylist(linhas, schema=ESQUEMA),
                diretorio / "linhas.parquet",
            )
            for nome, dados in (("quarentena", erros), ("resumo", resumo)):
                (diretorio / f"{nome}.json").write_text(
                    serializar(dados), encoding="utf-8"
                )
        return diretorio, {**resumo, "mudancas": mudancas}
    finally:
        db.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("origem", type=Path)
    p.add_argument("destino", help="Arquivo, postgres ou sqlserver")
    p.add_argument("--saida", type=Path, default=Path("resultado"))
    p.add_argument("--bucket", help="Publicação opcional no S3")
    args = p.parse_args()
    destino = (
        extrair(args.destino, os.environ["CONCILIACAO_DSN"])
        if args.destino in ("postgres", "sqlserver")
        else ler(Path(args.destino))
    )
    local, resultado = executar(ler(args.origem), destino, args.saida)
    if args.bucket:
        publicar(local, args.bucket)
    print(json.dumps(resultado, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
