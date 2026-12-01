"""
Leitura do snapshot local do Data Dragon (gerado por scripts/baixar_datadragon.py).
"""
from __future__ import annotations

import csv
import html
import json
import re
from functools import lru_cache
from pathlib import Path

PROC = Path(__file__).resolve().parents[2] / "data" / "processed"
RAW = Path(__file__).resolve().parents[2] / "data" / "raw"


class NaoEncontrado(LookupError):
    """Algo pedido pelo usuário (ex.: campeão) não existe no snapshot."""


@lru_cache
def valores_ouro() -> dict:
    """c_H, c_A, c_MR do patch fixado (ouro por ponto de atributo)."""
    return json.loads((PROC / "valores_ouro.json").read_text(encoding="utf-8"))


@lru_cache
def campeoes() -> dict[str, dict]:
    """Dicionário id -> status base do campeão."""
    with (PROC / "campeoes.csv").open(encoding="utf-8") as fp:
        linhas = list(csv.DictReader(fp))
    numericos = ("hp", "hp_por_nivel", "armadura", "armadura_por_nivel",
                 "resist_magica", "resist_magica_por_nivel", "ataque", "magia", "defesa")
    for ln in linhas:
        for k in numericos:
            ln[k] = float(ln[k])
    return {ln["id"]: ln for ln in linhas}


@lru_cache
def itens() -> list[dict]:
    with (PROC / "itens.csv").open(encoding="utf-8") as fp:
        linhas = list(csv.DictReader(fp))
    for ln in linhas:
        for k in ("ouro_total", "vida", "armadura", "resist_magica", "eficiencia_defensiva_pct"):
            ln[k] = float(ln[k])
    return linhas


_TAG = re.compile(r"<\s*(/?)\s*([A-Za-z]+)[^>]*>")


def _limpar_descricao(bruto: str) -> str:
    """Converte o HTML próprio da Riot (<mainText>, <passive>...) em HTML seguro.

    Todo texto é escapado; cada tag vira <span class="dd-nome"> sem atributos;
    <br> e <li> viram quebras de linha. Nada vindo do arquivo é repassado como está.
    """
    saida, pos = [], 0
    for m in _TAG.finditer(bruto):
        saida.append(html.escape(bruto[pos:m.start()]))
        fecha, nome = m.group(1) == "/", m.group(2).lower()
        if nome == "br":
            saida.append("<br>")
        elif nome == "li":
            saida.append("" if fecha else "<br>• ")
        elif nome != "font":
            saida.append("</span>" if fecha else f'<span class="dd-{nome}">')
        pos = m.end()
    saida.append(html.escape(bruto[pos:]))
    limpo = "".join(saida)
    limpo = re.sub(r"(?:<br>\s*){3,}", "<br><br>", limpo)  # no máximo uma linha em branco
    return re.sub(r"(?:<br>\s*)+((?:</span>\s*)*)$", r"\1", limpo)  # sem quebras sobrando no fim


@lru_cache
def descricoes_itens() -> dict[str, dict]:
    """Descrição completa de cada item defensivo, lida do JSON original do Data Dragon."""
    caminho = RAW / valores_ouro()["versao"] / "item.json"
    brutos = json.loads(caminho.read_text(encoding="utf-8"))["data"]
    return {i["id"]: {"descricao_html": _limpar_descricao(brutos[i["id"]].get("description", "")),
                      "resumo": brutos[i["id"]].get("plaintext", "")}
            for i in itens() if i["id"] in brutos}


# Campeões conhecidos por causar uma parte relevante do dano como dano VERDADEIRO
# (passivas/ultimates que ignoram armadura e RM). Fração estimada: hipótese do modelo.
DANO_VERDADEIRO = {
    "Vayne": 0.25, "Fiora": 0.25, "Gwen": 0.20, "Camille": 0.15, "Darius": 0.15,
    "Olaf": 0.15, "Chogath": 0.15, "Garen": 0.15, "MasterYi": 0.15, "Sett": 0.10,
    "KSante": 0.10,
}


def dano_do_time(ids: list[str]) -> dict:
    """Estima a composição de dano (p_f, p_m, p_v) de um time inimigo.

    Para cada campeão usamos as notas de 0 a 10 do Data Dragon:
        físico  = (1 - v) * ataque / (ataque + magia)
        mágico  = (1 - v) * magia  / (ataque + magia)
        verdadeiro = v  (tabela DANO_VERDADEIRO; 0 para os demais)
    O time é a média simples dos campeões (todos pesam igual).
    """
    if not 1 <= len(ids) <= 5:
        raise ValueError("Escolha de 1 a 5 campeões inimigos.")
    detalhes = []
    for texto in ids:
        c = buscar_campeao(texto)
        v = DANO_VERDADEIRO.get(c["id"], 0.0)
        soma = c["ataque"] + c["magia"] or 1.0
        detalhes.append({
            "id": c["id"], "nome": c["nome"], "ataque": c["ataque"], "magia": c["magia"],
            "p_f": (1 - v) * c["ataque"] / soma, "p_m": (1 - v) * c["magia"] / soma, "p_v": v,
        })
    n = len(detalhes)
    p_f = round(sum(d["p_f"] for d in detalhes) / n, 4)
    p_m = round(sum(d["p_m"] for d in detalhes) / n, 4)
    return {"p_f": p_f, "p_m": p_m, "p_v": round(1 - p_f - p_m, 4), "campeoes": detalhes}


def status_no_nivel(base: float, crescimento: float, nivel: int) -> float:
    """Status de um campeão no nível n (fórmula de crescimento do LoL):

        stat(n) = base + crescimento * (n - 1) * (0,7025 + 0,0175 * (n - 1))

    O crescimento não é linear: os primeiros níveis rendem um pouco menos.
    No nível 18 o fator vale 17 * 1,0 = 17, ou seja, base + 17 * crescimento.
    """
    if not 1 <= nivel <= 18:
        raise ValueError("O nível precisa estar entre 1 e 18.")
    n = nivel - 1
    return base + crescimento * n * (0.7025 + 0.0175 * n)


def buscar_campeao(texto: str) -> dict:
    """Acha o campeão pelo id ('MonkeyKing') ou pelo nome ('Wukong'), sem diferenciar maiúsculas."""
    alvo = texto.strip().casefold()
    for c in campeoes().values():
        if alvo in (c["id"].casefold(), c["nome"].casefold()):
            return c
    raise NaoEncontrado(f"Campeão '{texto}' não encontrado no patch {valores_ouro()['versao']}.")


def status_campeao(champ_id: str, nivel: int) -> dict[str, float]:
    """Vida, armadura e RM de um campeão num nível, sem itens."""
    c = buscar_campeao(champ_id)
    return {
        "H0": status_no_nivel(c["hp"], c["hp_por_nivel"], nivel),
        "A0": status_no_nivel(c["armadura"], c["armadura_por_nivel"], nivel),
        "MR": status_no_nivel(c["resist_magica"], c["resist_magica_por_nivel"], nivel),
    }
