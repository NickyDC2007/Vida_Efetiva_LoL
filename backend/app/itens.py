"""
Itens reais da loja: comparação item a item e a melhor combinação dentro do orçamento.

O modelo contínuo (modelo.py) trata Vida e Armadura como se fossem compradas "a granel".
Na loja, os atributos vêm em PACOTES (itens). Aqui resolvemos a versão discreta:

    escolher um conjunto de itens com  custo total <= G  e  no máximo 6 itens
    que maximize a vida efetiva  E(H0 + Σvida, A0 + Σarmadura, MR + Σrm).

Regras de compra do jogo respeitadas:
  - componentes (ex.: Cristal de Rubi) podem se repetir (até 3 de cada);
  - itens completos não se repetem;
  - no máximo um par de botas;
  - itens iniciais de rota/suporte ficam de fora.

Como é um problema de combinação (tipo "mochila"), não dá para usar derivada.
Usamos busca exaustiva com dois cortes que não perdem a resposta ótima:
  1. dominância: se um item custa menos (ou igual) e dá pelo menos os mesmos atributos
     que outro, o pior nunca precisa ser considerado;
  2. a busca para quando o ouro restante não paga nem o item mais barato.
"""
from __future__ import annotations

from . import dados, modelo

MAX_ITENS = 6
MAX_REPETICOES_COMPONENTE = 3


def _atributos(it: dict) -> tuple[float, float, float]:
    return it["vida"], it["armadura"], it["resist_magica"]


def _domina(a: dict, b: dict) -> bool:
    """a domina b: custa no máximo o mesmo e dá pelo menos o mesmo em tudo (e é diferente)."""
    va, vb = _atributos(a), _atributos(b)
    return (a["ouro_total"] <= b["ouro_total"] and all(x >= y for x, y in zip(va, vb))
            and (a["ouro_total"] < b["ouro_total"] or va != vb))


def candidatos(incluir_rm: bool = True) -> list[dict]:
    itens = [i for i in dados.itens() if i["categoria"] != "inicial"
             and (incluir_rm or i["resist_magica"] == 0)]
    # dominância só vale entre itens com a mesma regra de compra
    # (um componente repetível não substitui um par de botas, por exemplo)
    sobram = []
    for b in itens:
        if not any(_domina(a, b) and _mesma_regra(a, b) for a in itens):
            sobram.append(b)
    return sorted(sobram, key=lambda i: i["ouro_total"])


def _mesma_regra(a: dict, b: dict) -> bool:
    if a["categoria"] == "botas" or b["categoria"] == "botas":
        return a["categoria"] == b["categoria"]
    # um componente repetível pode substituir um item completo (é ainda mais flexível)
    return not (a["categoria"] == "completo" and b["categoria"] == "componente")


def comparar(p: modelo.Parametros, ids: list[str]) -> list[dict]:
    """Ganho de vida efetiva de cada item, comprado sozinho, para o campeão da persona."""
    if not 1 <= len(ids) <= 12:
        raise ValueError("Escolha de 1 a 12 itens para comparar.")
    por_id = {i["id"]: i for i in dados.itens()}
    antes = modelo.vida_efetiva(p.H0, p.A0, p.MR, p.p_f, p.p_m, p.p_v)
    linhas = []
    for item_id in ids:
        it = por_id.get(str(item_id))
        if it is None:
            raise dados.NaoEncontrado(f"Item {item_id} não está na lista de itens defensivos.")
        depois = modelo.vida_efetiva(p.H0 + it["vida"], p.A0 + it["armadura"], p.MR + it["resist_magica"],
                                     p.p_f, p.p_m, p.p_v)
        ganho = depois - antes
        # Referência do modelo: o mesmo ouro dividido de forma ótima entre Vida e Armadura
        q = modelo.Parametros(**{**p.__dict__, "G": it["ouro_total"]})
        ganho_otimo = modelo.otimizar(q).f_otimo - antes
        linhas.append({
            **it,
            "vida_efetiva_depois": depois,
            "ganho": ganho,
            "ganho_por_1000": 1000 * ganho / it["ouro_total"],
            "ganho_otimo_mesmo_ouro": ganho_otimo,
            "aproveitamento_pct": 100 * ganho / ganho_otimo if ganho_otimo > 0 else None,
        })
    linhas.sort(key=lambda l: l["ganho_por_1000"], reverse=True)
    return linhas


def melhor_build(p: modelo.Parametros, incluir_rm: bool = True, top: int = 3) -> dict:
    """As `top` melhores combinações de itens reais que cabem em G."""
    lista = candidatos(incluir_rm)
    antes = modelo.vida_efetiva(p.H0, p.A0, p.MR, p.p_f, p.p_m, p.p_v)
    melhores: list[tuple[float, tuple[int, ...]]] = []
    avaliadas = 0

    def registrar(valor: float, escolha: tuple[int, ...]):
        melhores.append((valor, escolha))
        melhores.sort(key=lambda t: -t[0])
        del melhores[top:]

    def busca(inicio: int, ouro: float, H: float, A: float, M: float,
              escolha: tuple[int, ...], botas: bool):
        nonlocal avaliadas
        avaliadas += 1
        if escolha:
            registrar(modelo.vida_efetiva(H, A, M, p.p_f, p.p_m, p.p_v), escolha)
        if len(escolha) == MAX_ITENS:
            return
        for j in range(inicio, len(lista)):
            it = lista[j]
            if it["ouro_total"] > ouro:
                break  # lista ordenada por preço: os próximos também não cabem
            if it["categoria"] == "botas" and botas:
                continue
            if it["categoria"] == "componente":
                if escolha.count(j) >= MAX_REPETICOES_COMPONENTE:
                    continue
                prox = j  # pode repetir
            else:
                prox = j + 1  # não repete
            busca(prox, ouro - it["ouro_total"], H + it["vida"], A + it["armadura"],
                  M + it["resist_magica"], escolha + (j,), botas or it["categoria"] == "botas")

    busca(0, p.G, p.H0, p.A0, p.MR, (), False)

    def descrever(valor: float, escolha: tuple[int, ...]) -> dict:
        itens_escolhidos = [lista[j] for j in escolha]
        custo = sum(i["ouro_total"] for i in itens_escolhidos)
        vo = dados.valores_ouro()
        # quanto os atributos valeriam comprados como itens básicos (Cristal, Couraça, Manto)
        valor_ouro = sum(i["vida"] * vo["c_H"] + i["armadura"] * vo["c_A"] + i["resist_magica"] * vo["c_MR"]
                         for i in itens_escolhidos)
        return {
            "valor_atributos": valor_ouro,
            "eficiencia_pct": 100 * valor_ouro / custo if custo else 0.0,
            "itens": itens_escolhidos,
            "custo": custo,
            "sobra": p.G - custo,
            "vida": sum(i["vida"] for i in itens_escolhidos),
            "armadura": sum(i["armadura"] for i in itens_escolhidos),
            "resist_magica": sum(i["resist_magica"] for i in itens_escolhidos),
            "vida_efetiva": valor,
            "ganho": valor - antes,
        }

    continuo = modelo.otimizar(p)
    return {
        "vida_efetiva_antes": antes,
        "combinacoes": [descrever(v, e) for v, e in melhores],
        "otimo_continuo": continuo.f_otimo,
        "itens_considerados": len(lista),
        "combinacoes_avaliadas": avaliadas,
    }
