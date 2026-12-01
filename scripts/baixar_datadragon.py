"""
Baixa um snapshot do Data Dragon (dados estáticos oficiais da Riot) para um
patch FIXO e gera os arquivos processados usados pelo sistema.

Uso:
    python scripts/baixar_datadragon.py              # usa o patch fixado abaixo
    python scripts/baixar_datadragon.py --versao 16.22.1
    python scripts/baixar_datadragon.py --ultima     # descobre o patch mais novo

Saídas:
    data/raw/<versao>/champion.json, item.json      (JSON original, sem alteração)
    data/processed/campeoes.csv                     (status base e por nível)
    data/processed/itens.csv                        (itens com Vida/Armadura/RM)
    data/processed/valores_ouro.json                (c_H, c_A, c_MR do patch)
"""
from __future__ import annotations

import argparse
import csv
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

PATCH_FIXADO = "16.23.1"
IDIOMA = "pt_BR"
BASE = "https://ddragon.leagueoflegends.com"
RAIZ = Path(__file__).resolve().parents[1]
RAW = RAIZ / "data" / "raw"
PROC = RAIZ / "data" / "processed"

# Itens "básicos" que dão um único atributo: definem o valor em ouro de cada
# ponto de atributo (mesmo método da LoL Wiki, página "Gold efficiency").
ITENS_REFERENCIA = {
    "c_H": ("1028", "FlatHPPoolMod"),  # Cristal de Rubi
    "c_A": ("1029", "FlatArmorMod"),  # Couraça de Pano
    "c_MR": ("1033", "FlatSpellBlockMod"),  # Manto Anula-Magia
}
MAPA_SUMMONERS_RIFT = "11"


def baixar_json(url: str) -> dict:
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    return resp.json()


def salvar_json(caminho: Path, dados) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")


def processar_campeoes(champ: dict) -> list[dict]:
    linhas = []
    for c in champ["data"].values():
        s = c["stats"]
        linhas.append({
            "id": c["id"],
            "nome": c["name"],
            "titulo": c["title"],
            "classes": "|".join(c["tags"]),
            "hp": s["hp"],
            "hp_por_nivel": s["hpperlevel"],
            "armadura": s["armor"],
            "armadura_por_nivel": s["armorperlevel"],
            "resist_magica": s["spellblock"],
            "resist_magica_por_nivel": s["spellblockperlevel"],
            # notas de 0 a 10 do próprio Data Dragon (usadas para estimar o dano do time inimigo)
            "ataque": c["info"]["attack"],
            "magia": c["info"]["magic"],
            "defesa": c["info"]["defense"],
        })
    return sorted(linhas, key=lambda r: r["nome"])


def valores_ouro(itens: dict) -> dict:
    out = {}
    for chave, (item_id, stat) in ITENS_REFERENCIA.items():
        it = itens["data"][item_id]
        out[chave] = it["gold"]["total"] / it["stats"][stat]
        out[f"{chave}_fonte"] = f"{it['name']} ({item_id}): {it['gold']['total']} de ouro / {it['stats'][stat]}"
    return out


def processar_itens(itens: dict, vo: dict) -> list[dict]:
    linhas = []
    for item_id, it in itens["data"].items():
        st = it.get("stats", {})
        hp = st.get("FlatHPPoolMod", 0)
        ar = st.get("FlatArmorMod", 0)
        rm = st.get("FlatSpellBlockMod", 0)
        if not (hp or ar or rm):
            continue
        if not it["gold"].get("purchasable") or not it.get("maps", {}).get(MAPA_SUMMONERS_RIFT):
            continue
        # Itens da loja padrão têm id de 4 dígitos; ids de 5-6 dígitos são
        # variantes especiais (outros modos / versões alternativas do mesmo item).
        if len(item_id) > 4:
            continue
        custo = it["gold"]["total"]
        if custo <= 0:
            continue
        valor = hp * vo["c_H"] + ar * vo["c_A"] + rm * vo["c_MR"]
        tags = it.get("tags", [])
        if "Lane" in tags:
            categoria = "inicial"  # itens de começo de jogo / de suporte
        elif "Boots" in tags:
            categoria = "botas"  # só um par por campeão
        elif it.get("into"):
            categoria = "componente"  # vira outro item; pode repetir
        else:
            categoria = "completo"  # item final; não repete
        linhas.append({
            "categoria": categoria,
            "id": item_id,
            "nome": it["name"],
            "ouro_total": custo,
            "vida": hp,
            "armadura": ar,
            "resist_magica": rm,
            # Quanto dos atributos defensivos "vale" em ouro / quanto custa.
            # < 100% => o resto do preço paga outros atributos ou o efeito passivo.
            "eficiencia_defensiva_pct": round(100 * valor / custo, 1),
        })
    return sorted(linhas, key=lambda r: (r["ouro_total"], r["nome"]))


def baixar_imagens(versao: str, campeoes: list[dict], itens: list[dict]) -> int:
    """Fotos dos campeões e ícones dos itens (o front usa a CDN se faltarem)."""
    pedidos = [(f"{BASE}/cdn/{versao}/img/champion/{c['id']}.png", RAW / versao / "img" / "champion" / f"{c['id']}.png")
               for c in campeoes]
    pedidos += [(f"{BASE}/cdn/{versao}/img/item/{i['id']}.png", RAW / versao / "img" / "item" / f"{i['id']}.png")
                for i in itens]

    def baixar(par):
        url, destino = par
        if destino.exists():
            return 0
        destino.parent.mkdir(parents=True, exist_ok=True)
        r = requests.get(url, timeout=30)
        r.raise_for_status()
        destino.write_bytes(r.content)
        return 1

    with ThreadPoolExecutor(max_workers=8) as ex:
        return sum(ex.map(baixar, pedidos))


def salvar_csv(caminho: Path, linhas: list[dict]) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("w", newline="", encoding="utf-8") as fp:
        w = csv.DictWriter(fp, fieldnames=list(linhas[0].keys()))
        w.writeheader()
        w.writerows(linhas)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--versao", default=PATCH_FIXADO)
    ap.add_argument("--ultima", action="store_true", help="usa o patch mais recente")
    ap.add_argument("--sem-imagens", action="store_true", help="não baixa fotos e ícones")
    args = ap.parse_args()

    versao = baixar_json(f"{BASE}/api/versions.json")[0] if args.ultima else args.versao
    print(f"Patch: {versao}")

    champ = baixar_json(f"{BASE}/cdn/{versao}/data/{IDIOMA}/champion.json")
    itens = baixar_json(f"{BASE}/cdn/{versao}/data/{IDIOMA}/item.json")
    salvar_json(RAW / versao / "champion.json", champ)
    salvar_json(RAW / versao / "item.json", itens)

    vo = valores_ouro(itens)
    campeoes = processar_campeoes(champ)
    lista_itens = processar_itens(itens, vo)

    salvar_csv(PROC / "campeoes.csv", campeoes)
    salvar_csv(PROC / "itens.csv", lista_itens)
    salvar_json(PROC / "valores_ouro.json", {"versao": versao, "idioma": IDIOMA, **vo})

    if not args.sem_imagens:
        print(f"{baixar_imagens(versao, campeoes, lista_itens)} imagens novas baixadas")
    print(f"{len(campeoes)} campeões, {len(lista_itens)} itens defensivos")
    print(f"c_H = {vo['c_H']:.4f}  c_A = {vo['c_A']:.4f}  c_MR = {vo['c_MR']:.4f}")


if __name__ == "__main__":
    main()
