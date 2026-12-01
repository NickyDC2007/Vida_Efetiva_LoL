"""
Persistência dos cenários em SQLite (um arquivo só, sem servidor de banco).

Cada linha guarda:
  - as ENTRADAS já resolvidas (H0, A0, MR, G, p_f, p_m, p_v, c_H, c_A), que bastam
    para recalcular o ótimo mesmo sem o snapshot do Data Dragon;
  - o RESULTADO (x*, f(x*), tipo), para listar sem recalcular;
  - campos de contexto (nome, campeão, nível, patch).
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

DB_PADRAO = Path(__file__).resolve().parents[2] / "data" / "cenarios.sqlite3"

COLUNAS_ENTRADA = ["nome", "campeao", "nivel", "H0", "A0", "MR", "G",
                   "p_f", "p_m", "p_v", "c_H", "c_A", "patch"]
COLUNAS_RESULTADO = ["x_otimo", "ouro_armadura", "H_otimo", "A_otimo", "f_otimo", "tipo"]
COLUNAS = ["id", "criado_em", *COLUNAS_ENTRADA, *COLUNAS_RESULTADO]

SCHEMA = """
CREATE TABLE IF NOT EXISTS cenarios (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    criado_em     TEXT    NOT NULL,              -- data/hora ISO 8601
    nome          TEXT,                          -- rótulo dado pela persona
    campeao       TEXT,                          -- id do Data Dragon (ou NULL no modo manual)
    nivel         INTEGER,
    H0            REAL    NOT NULL,              -- vida atual
    A0            REAL    NOT NULL,              -- armadura atual
    MR            REAL    NOT NULL,              -- resistência mágica atual
    G             REAL    NOT NULL,              -- orçamento de ouro
    p_f           REAL    NOT NULL,              -- fração de dano físico
    p_m           REAL    NOT NULL,              -- fração de dano mágico
    p_v           REAL    NOT NULL,              -- fração de dano verdadeiro
    c_H           REAL    NOT NULL,              -- ouro por ponto de vida
    c_A           REAL    NOT NULL,              -- ouro por ponto de armadura
    patch         TEXT,
    x_otimo       REAL    NOT NULL,              -- ouro ótimo em Vida
    ouro_armadura REAL    NOT NULL,              -- G - x*
    H_otimo       REAL    NOT NULL,
    A_otimo       REAL    NOT NULL,
    f_otimo       REAL    NOT NULL,              -- vida efetiva no ótimo
    tipo          TEXT    NOT NULL               -- 'interior' ou 'borda'
);
"""


class Repositorio:
    def __init__(self, caminho: Path | str = DB_PADRAO):
        self.caminho = Path(caminho)
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        with self._conexao() as con:
            con.executescript(SCHEMA)

    @contextmanager
    def _conexao(self):
        con = sqlite3.connect(self.caminho)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        finally:
            con.close()

    def inserir(self, dados: dict) -> int:
        linha = {k: dados.get(k) for k in COLUNAS_ENTRADA + COLUNAS_RESULTADO}
        linha["criado_em"] = dados.get("criado_em") or datetime.now().isoformat(timespec="seconds")
        cols = list(linha.keys())
        sql = f"INSERT INTO cenarios ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
        with self._conexao() as con:
            cur = con.execute(sql, [linha[c] for c in cols])
            return int(cur.lastrowid)

    def listar(self) -> list[dict]:
        with self._conexao() as con:
            rows = con.execute("SELECT * FROM cenarios ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]

    def obter(self, cenario_id: int) -> dict | None:
        with self._conexao() as con:
            r = con.execute("SELECT * FROM cenarios WHERE id = ?", (cenario_id,)).fetchone()
        return dict(r) if r else None

    def excluir(self, cenario_id: int) -> bool:
        with self._conexao() as con:
            cur = con.execute("DELETE FROM cenarios WHERE id = ?", (cenario_id,))
            return cur.rowcount > 0
