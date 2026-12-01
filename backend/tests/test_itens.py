"""Testes dos modos novos: time inimigo, comparar itens e melhor combinação de itens reais."""
from collections import Counter

import pytest
from fastapi.testclient import TestClient

from backend.app import dados, itens, modelo
from backend.app.main import criar_app


@pytest.fixture
def cliente(tmp_path):
    return TestClient(criar_app(tmp_path / "teste.sqlite3"))


def malphite(G=3000, **kw):
    return modelo.Parametros(**dados.status_campeao("Malphite", 11), G=G, **kw)


# ------------------------------------------------------------ time inimigo
def test_dano_do_time_soma_1_e_usa_notas_do_data_dragon():
    r = dados.dano_do_time(["Zed", "Lux"])
    assert r["p_f"] + r["p_m"] + r["p_v"] == pytest.approx(1)
    zed = r["campeoes"][0]
    assert zed["p_f"] == pytest.approx(9 / 10)  # ataque 9, magia 1


def test_dano_verdadeiro_da_vayne():
    assert dados.dano_do_time(["Vayne"])["p_v"] == pytest.approx(0.25)


def test_endpoint_dano_do_time(cliente):
    assert cliente.get("/api/team-damage?ids=Ahri,Zed").status_code == 200
    r = cliente.get("/api/team-damage?ids=Zezinho")
    assert r.status_code == 404 and "não encontrado" in r.json()["erro"]
    r = cliente.get("/api/team-damage?ids=Ahri,Zed,Lux,Vayne,Darius,Garen")
    assert r.status_code == 422 and "1 a 5" in r.json()["erro"]


# ---------------------------------------------------------- comparar itens
def test_ganho_de_um_item_e_a_diferenca_de_vida_efetiva():
    p = malphite(p_f=1.0)
    rubi = next(l for l in itens.comparar(p, ["1028"]))
    antes = modelo.vida_efetiva(p.H0, p.A0, p.MR, 1, 0, 0)
    depois = modelo.vida_efetiva(p.H0 + 150, p.A0, p.MR, 1, 0, 0)
    assert rubi["ganho"] == pytest.approx(depois - antes)


def test_comparar_ordena_por_ganho_por_ouro(cliente):
    corpo = {"campeao": "Malphite", "nivel": 11, "p_f": 0.8, "p_m": 0.15, "p_v": 0.05,
             "itens": ["1028", "1029", "1033", "1011"]}
    r = cliente.post("/api/compare-items", json=corpo).json()
    ganhos = [i["ganho_por_1000"] for i in r["itens"]]
    assert ganhos == sorted(ganhos, reverse=True)
    assert r["itens"][-1]["nome"] == "Manto Anula-Magia"  # RM rende pouco contra 15% mágico


def test_comparar_item_inexistente(cliente):
    r = cliente.post("/api/compare-items", json={"H0": 1500, "A0": 100, "itens": ["9999"]})
    assert r.status_code == 404


# ------------------------------------------------------- melhor combinação
def _valido(combo: list[dict], G: float) -> bool:
    cont = Counter(i["id"] for i in combo)
    return (sum(i["ouro_total"] for i in combo) <= G and len(combo) <= itens.MAX_ITENS
            and sum(i["categoria"] == "botas" for i in combo) <= 1
            and all(n == 1 or combo_i["categoria"] == "componente"
                    for combo_i in combo for n in [cont[combo_i["id"]]])
            and all(n <= itens.MAX_REPETICOES_COMPONENTE for n in cont.values()))


@pytest.mark.parametrize("G, pf, pm, pv", [(1200, 1, 0, 0), (1800, 0.6, 0.35, 0.05), (2100, 0.3, 0.7, 0)])
def test_busca_com_cortes_igual_forca_bruta_sem_cortes(G, pf, pm, pv):
    """A dominância e a ordem por preço não podem esconder a melhor combinação."""
    p = malphite(G=G, p_f=pf, p_m=pm, p_v=pv)
    rapido = itens.melhor_build(p)["combinacoes"][0]["vida_efetiva"]

    # Referência: TODOS os itens (sem a regra de dominância), todos os tamanhos de 1 a 6.
    todos = sorted((i for i in dados.itens() if i["categoria"] != "inicial" and i["ouro_total"] <= G),
                   key=lambda i: i["ouro_total"])
    melhor = 0.0

    def gera(inicio, ouro, combo):
        nonlocal melhor
        if combo and _valido(combo, G):
            v = modelo.vida_efetiva(p.H0 + sum(i["vida"] for i in combo),
                                    p.A0 + sum(i["armadura"] for i in combo),
                                    p.MR + sum(i["resist_magica"] for i in combo), pf, pm, pv)
            melhor = max(melhor, v)
        if len(combo) == itens.MAX_ITENS:
            return
        for j in range(inicio, len(todos)):
            if todos[j]["ouro_total"] > ouro:
                break
            gera(j, ouro - todos[j]["ouro_total"], combo + [todos[j]])

    gera(0, G, [])
    assert rapido == pytest.approx(melhor, rel=1e-12)


def test_melhor_build_respeita_regras_do_jogo():
    for G in (2500, 6000, 9000):
        r = itens.melhor_build(malphite(G=G, p_f=0.7, p_m=0.25, p_v=0.05))
        for c in r["combinacoes"]:
            assert _valido(c["itens"], G)
            assert c["sobra"] == pytest.approx(G - c["custo"])


def test_descricoes_dos_itens_sao_html_seguro(cliente):
    itens_api = {i["id"]: i for i in cliente.get("/api/items").json()}
    warmog = itens_api["3083"]["descricao_html"]
    assert '<span class="dd-passive">' in warmog and "<mainText>" not in warmog
    assert dados._limpar_descricao('<img src=x onerror=alert(1)><b>oi</b> 1 < 2') == '<span class="dd-img"><span class="dd-b">oi</span> 1 &lt; 2'


def test_limite_de_ouro_30000(cliente):
    r = cliente.post("/api/optimize", json={"H0": 1500, "A0": 100, "G": 30001})
    assert r.status_code == 422 and "30000" in r.json()["erro"]


def test_endpoint_melhor_build(cliente):
    corpo = {"campeao": "Malphite", "nivel": 11, "G": 3000, "p_f": 0.8, "p_m": 0.15, "p_v": 0.05}
    r = cliente.post("/api/best-build", json=corpo).json()
    assert 1 <= len(r["combinacoes"]) <= 3
    assert r["combinacoes"][0]["vida_efetiva"] >= r["combinacoes"][-1]["vida_efetiva"]
    sem_rm = cliente.post("/api/best-build", json={**corpo, "incluir_rm": False}).json()
    assert all(i["resist_magica"] == 0 for c in sem_rm["combinacoes"] for i in c["itens"])
