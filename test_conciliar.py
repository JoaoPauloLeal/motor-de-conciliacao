from pathlib import Path
from unittest.mock import Mock
import sqlite3
import pytest
from conciliar import comparar, executar, ler, publicar, centavos, extrair


@pytest.mark.parametrize(
    "valor,esperado", [("12,1", 1210), ("-0.01", -1), (0, 0), ("125.90", 12590)]
)
def test_centavos(valor, esperado):
    assert centavos(valor) == esperado


@pytest.mark.parametrize("valor", [None, "Infinity", "1.111", "1e5", "NaN", "1.234,00"])
def test_nao_arredonda(valor):
    with pytest.raises(ValueError):
        centavos(valor)


def test_exemplo(tmp_path):
    a, b = ler(Path("exemplo/origem.csv")), ler(Path("exemplo/destino.json"))
    local, res = executar(a, b, tmp_path)
    assert res["quarentena"] == 3
    assert res["saldo_centavos"] == -6250
    assert res["contagem"] == {"EXTRA": 1, "OK": 1, "DIVERGENTE": 1, "AUSENTE": 1}
    assert len(ler(local / "linhas.parquet")) == 4
    assert executar(a, b, tmp_path)[1]["mudancas"] == 0
    cliente = Mock()
    publicar(local, "demo", cliente)
    assert cliente.upload_file.call_count == 2
    assert "quarentena" not in str(cliente.mock_calls)


def test_duplicados_bloqueiam_os_dois_lados():
    r = dict(id="X", valor="6")
    linhas, erros = comparar([r, r], [r])
    assert not linhas and len(erros) == 2


def test_historico_incremental(tmp_path):
    r = dict(id="01", valor="2")
    for a, b in [([r], []), ([r], [r]), ([], [])]:
        assert executar(a, b, tmp_path)[1]["mudancas"] == 1
    with sqlite3.connect(tmp_path / "historico.db") as db:
        assert db.execute("select count(*) from mudanca").fetchone()[0] == 3
        assert db.execute("select count(*) from atual").fetchone()[0] == 0


@pytest.mark.parametrize(
    "modulo,banco", [("psycopg", "postgres"), ("pyodbc", "sqlserver")]
)
def test_bancos(monkeypatch, modulo, banco):
    from unittest.mock import MagicMock

    cliente = MagicMock()
    cliente.cursor.return_value.__enter__.return_value.__iter__.return_value = iter(
        [(7, 12)]
    )
    monkeypatch.setattr(modulo + ".connect", lambda *a, **kw: cliente)
    assert extrair(banco, "exemplo") == [{"id": "7", "valor": 12}]
    cliente.close.assert_called_once()


def test_lote_sintetico_de_dez_mil():
    lote = [dict(id=str(n), valor="1.19") for n in range(10000)]
    saida, erros = comparar(lote, list(reversed(lote)))
    assert not erros and len(saida) == 10000 and all(r["estado"] == "OK" for r in saida)
