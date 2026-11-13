from pathlib import Path

import duckdb
import pytest

from ingestao import sincronia

RELACAO = "aneel_empreendimentos_gd"
TECNICO = "aneel_gd_fotovoltaica_tecnico"


def _parquet(dir_raw: Path, tabela: str, *datas: str) -> None:
    valores = ", ".join(f"('{d}')" for d in datas)
    duckdb.execute(
        f"copy (select * from (values {valores}) as t(DatGeracaoConjuntoDados)) "
        f"to '{(dir_raw / (tabela + '.parquet')).as_posix()}' (format parquet)"
    )


def test_mesma_publicacao_esta_sincronizada(tmp_path):
    _parquet(tmp_path, RELACAO, "2026-10-10", "2026-10-10")
    _parquet(tmp_path, TECNICO, "2026-10-10")
    ok, mensagem = sincronia.verificar(tmp_path)
    assert ok
    assert "2026-10-10" in mensagem


def test_publicacoes_diferentes_nao_estao_sincronizadas(tmp_path):
    _parquet(tmp_path, RELACAO, "2026-11-10")
    _parquet(tmp_path, TECNICO, "2026-10-10")
    ok, mensagem = sincronia.verificar(tmp_path)
    assert not ok
    assert "2026-11-10" in mensagem and "2026-10-10" in mensagem


def test_arquivo_ausente_falha_alto(tmp_path):
    _parquet(tmp_path, RELACAO, "2026-10-10")
    with pytest.raises(FileNotFoundError):
        sincronia.verificar(tmp_path)


def test_main_escreve_a_saida_do_github(tmp_path, monkeypatch, capsys):
    _parquet(tmp_path, RELACAO, "2026-11-10")
    _parquet(tmp_path, TECNICO, "2026-10-10")
    saida = tmp_path / "saida.txt"
    resumo = tmp_path / "resumo.md"
    monkeypatch.setenv("GITHUB_OUTPUT", str(saida))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(resumo))

    sincronia.main(["--dir-raw", str(tmp_path)])

    assert saida.read_text(encoding="utf-8") == "sincronizado=false\n"
    assert "Aguardando a ANEEL" in resumo.read_text(encoding="utf-8")
    assert "::warning" in capsys.readouterr().out
