from datetime import date
from pathlib import Path

import duckdb
import pytest
import requests

from ingestao import portal


class _Resposta:
    def __init__(self, status: int = 200):
        self.status = status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f"HTTP {self.status}")


def _get_com(*resultados):
    """Devolve um get falso que entrega, em ordem, respostas ou exceções."""
    fila = list(resultados)
    chamadas = []

    def get(*args, **kwargs):
        chamadas.append(kwargs)
        item = fila.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    get.chamadas = chamadas
    return get


def test_portal_que_responde_e_acessivel():
    get = _get_com(_Resposta(200))
    ok, erro = portal.portal_acessivel(get=get, dormir=lambda s: None)
    assert ok and erro == ""
    assert get.chamadas[0]["timeout"] == portal.TIMEOUT_S


def test_tenta_de_novo_e_acaba_acessivel():
    pausas = []
    get = _get_com(requests.ConnectTimeout(), requests.ConnectTimeout(), _Resposta(200))
    ok, _ = portal.portal_acessivel(get=get, dormir=pausas.append)
    assert ok
    assert pausas == [portal.PAUSA_S, portal.PAUSA_S]


def test_timeout_nas_tentativas_e_inacessivel():
    pausas = []
    get = _get_com(*[requests.ConnectTimeout()] * portal.TENTATIVAS)
    ok, erro = portal.portal_acessivel(get=get, dormir=pausas.append)
    assert not ok
    assert erro == "ConnectTimeout"
    assert len(pausas) == portal.TENTATIVAS - 1  # não espera depois da última


def test_resposta_de_erro_conta_como_inacessivel():
    get = _get_com(*[_Resposta(503)] * portal.TENTATIVAS)
    ok, erro = portal.portal_acessivel(get=get, dormir=lambda s: None)
    assert not ok
    assert erro == "HTTPError"


def test_dados_recentes_so_avisa():
    nivel, mensagem = portal.avaliar("ConnectTimeout", date(2026, 10, 10), date(2026, 11, 30))
    assert nivel == "warning"
    assert "10/10/2026" in mensagem and "51 dias" in mensagem


def test_dados_muito_velhos_viram_erro():
    nivel, mensagem = portal.avaliar("ConnectTimeout", date(2026, 10, 10), date(2026, 12, 30))
    assert nivel == "error"
    assert "81 dias" in mensagem


def test_sem_marts_so_avisa():
    nivel, _ = portal.avaliar("ConnectTimeout", None, date(2026, 11, 30))
    assert nivel == "warning"


def test_ultima_publicacao_le_o_mart(tmp_path: Path):
    duckdb.execute(
        f"copy (select date '2026-10-10' as data_publicacao_dados) "
        f"to '{(tmp_path / 'mart_gd_solar_resumo.parquet').as_posix()}' (format parquet)"
    )
    assert portal.ultima_publicacao(tmp_path) == date(2026, 10, 10)
    assert portal.ultima_publicacao(tmp_path / "nao_existe") is None


def test_main_inacessivel_antigo_sai_com_erro(tmp_path, monkeypatch, capsys):
    duckdb.execute(
        f"copy (select date '2020-01-01' as data_publicacao_dados) "
        f"to '{(tmp_path / 'mart_gd_solar_resumo.parquet').as_posix()}' (format parquet)"
    )
    saida = tmp_path / "saida.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(saida))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(portal, "portal_acessivel", lambda: (False, "ConnectTimeout"))

    with pytest.raises(SystemExit) as saiu:
        portal.main(["--dir-marts", str(tmp_path)])

    assert saiu.value.code == 1
    assert saida.read_text(encoding="utf-8") == "acessivel=false\n"
    assert "::error" in capsys.readouterr().out


def test_main_acessivel_escreve_a_saida(tmp_path, monkeypatch):
    saida = tmp_path / "saida.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(saida))
    monkeypatch.setattr(portal, "portal_acessivel", lambda: (True, ""))
    portal.main(["--dir-marts", str(tmp_path)])
    assert saida.read_text(encoding="utf-8") == "acessivel=true\n"
