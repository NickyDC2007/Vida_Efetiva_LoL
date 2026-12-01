"""Testes da API: otimização, erros com mensagens claras e persistência de cenários."""
import csv
import io
import json

import pytest
from fastapi.testclient import TestClient

from backend.app import modelo
from backend.app.main import criar_app


@pytest.fixture
def cliente(tmp_path):
    # banco temporário: os testes não mexem no banco real
    return TestClient(criar_app(tmp_path / "teste.sqlite3"))


MALPHITE = {"campeao": "Malphite", "nivel": 11, "G": 3000}


# ------------------------------------------------------------- otimização
def test_otimizar_modo_manual(cliente):
    r = cliente.post("/api/optimize", json={"H0": 1500, "A0": 100, "G": 1000})
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["resultado"]["x_otimo"] == pytest.approx(500)
    assert corpo["resultado"]["tipo"] == "interior"
    assert len(corpo["curva"]["x"]) == len(corpo["curva"]["f"]) == len(corpo["curva"]["df"])
    assert corpo["sensibilidade"][-1]["p_f"] == 1.0
    assert corpo["entrada"]["patch"] == "16.23.1"


def test_otimizar_com_campeao(cliente):
    r = cliente.post("/api/optimize", json=MALPHITE).json()
    assert r["entrada"]["campeao_nome"] == "Malphite"
    assert r["resultado"]["x_otimo"] == pytest.approx(1230.9, abs=0.5)
    # Equivalência em itens básicos: 1 Cristal = 150 de vida
    assert r["equivalencia"]["cristais_rubi"] == pytest.approx(r["equivalencia"]["vida_ganha"] / 150)
    assert 1 <= len(r["itens_parecidos"]) <= 4


def test_campeao_por_nome_sem_maiusculas(cliente):
    r = cliente.post("/api/optimize", json={**MALPHITE, "campeao": "wukong"})
    assert r.status_code == 200
    assert r.json()["entrada"]["campeao"] == "MonkeyKing"


def test_itens_ja_comprados_somam_na_vida(cliente):
    sem = cliente.post("/api/optimize", json=MALPHITE).json()["entrada"]["H0"]
    com = cliente.post("/api/optimize", json={**MALPHITE, "vida_extra": 400}).json()["entrada"]["H0"]
    assert com == pytest.approx(sem + 400)


def test_api_bate_com_o_modelo(cliente):
    corpo = {"H0": 2100, "A0": 95, "MR": 60, "G": 2500, "p_f": 0.7, "p_m": 0.25, "p_v": 0.05}
    api = cliente.post("/api/optimize", json=corpo).json()["resultado"]["x_otimo"]
    direto = modelo.otimizar(modelo.Parametros(**corpo)).x_otimo
    assert api == pytest.approx(direto)


# ------------------------------------------------------------------ erros
@pytest.mark.parametrize("corpo, status, trecho", [
    ({"H0": 1500, "A0": 100, "G": -10}, 422, "orçamento (G)"),
    ({"H0": 1500, "A0": 100}, 422, "obrigatório"),
    ({"H0": 1500, "A0": 100, "G": "muito"}, 422, "número"),
    ({"H0": 1500, "A0": 100, "G": 1000, "p_f": 0.5, "p_m": 0.1}, 422, "somar 1"),
    ({"G": 1000}, 422, "Escolha um campeão"),
    ({"campeao": "Zezinho", "G": 1000}, 404, "não encontrado"),
    ({**MALPHITE, "nivel": 19}, 422, "nível"),
])
def test_erros_tem_mensagem_clara(cliente, corpo, status, trecho):
    r = cliente.post("/api/optimize", json=corpo)
    assert r.status_code == status
    assert trecho in r.json()["erro"]


# --------------------------------------------------------------- cenários
def test_salvar_listar_obter_excluir(cliente):
    novo = cliente.post("/api/scenarios", json={**MALPHITE, "nome": "Girrotinho mid game"})
    assert novo.status_code == 201
    c = novo.json()
    assert c["nome"] == "Girrotinho mid game" and c["campeao"] == "Malphite"
    assert c["x_otimo"] == pytest.approx(1230.9, abs=0.5)

    assert [x["id"] for x in cliente.get("/api/scenarios").json()] == [c["id"]]
    assert cliente.get(f"/api/scenarios/{c['id']}").json()["G"] == 3000
    assert cliente.delete(f"/api/scenarios/{c['id']}").status_code == 204
    r = cliente.get(f"/api/scenarios/{c['id']}")
    assert r.status_code == 404 and "não existe" in r.json()["erro"]


def test_exportar_e_importar_json_ida_e_volta(cliente, tmp_path):
    cliente.post("/api/scenarios", json={**MALPHITE, "nome": "A"})
    cliente.post("/api/scenarios", json={"H0": 1500, "A0": 100, "G": 1000, "nome": "B"})
    exp = cliente.get("/api/scenarios/export?formato=json")
    assert exp.status_code == 200 and "attachment" in exp.headers["content-disposition"]

    outro = TestClient(criar_app(tmp_path / "outro.sqlite3"))
    r = outro.post("/api/scenarios/import",
                   files={"arquivo": ("cenarios.json", exp.content, "application/json")}).json()
    assert r["importados"] == 2 and r["erros"] == []
    nomes = {c["nome"]: c for c in outro.get("/api/scenarios").json()}
    assert nomes["B"]["x_otimo"] == pytest.approx(500)


def test_exportar_e_importar_csv(cliente, tmp_path):
    cliente.post("/api/scenarios", json={**MALPHITE, "nome": "A"})
    exp = cliente.get("/api/scenarios/export?formato=csv")
    linhas = list(csv.DictReader(io.StringIO(exp.text)))
    assert linhas[0]["nome"] == "A"

    outro = TestClient(criar_app(tmp_path / "outro.sqlite3"))
    r = outro.post("/api/scenarios/import", files={"arquivo": ("c.csv", exp.content, "text/csv")})
    assert r.json()["importados"] == 1


def test_importacao_recalcula_e_aponta_linhas_com_erro(cliente):
    linhas = [
        {"nome": "ok", "H0": 1500, "A0": 100, "G": 1000, "x_otimo": 999999},  # resultado falso
        {"nome": "sem G", "H0": 1500, "A0": 100},
        {"nome": "frações erradas", "H0": 1500, "A0": 100, "G": 1000, "p_f": 0.3},
    ]
    r = cliente.post("/api/scenarios/import",
                     files={"arquivo": ("x.json", json.dumps(linhas).encode(), "application/json")})
    corpo = r.json()
    assert corpo["importados"] == 1
    assert [e["linha"] for e in corpo["erros"]] == [2, 3]
    salvo = cliente.get("/api/scenarios").json()[0]
    assert salvo["x_otimo"] == pytest.approx(500)  # ignorou o 999999 do arquivo


def test_importar_csv_com_ponto_e_virgula_e_virgula_decimal(cliente):
    texto = "nome;H0;A0;G;p_f;p_m;p_v\nexcel;1500,0;100;1000;1;0;0\n"
    r = cliente.post("/api/scenarios/import", files={"arquivo": ("e.csv", texto.encode(), "text/csv")})
    assert r.json()["importados"] == 1


def test_arquivo_de_exemplo_importa_sem_erros(cliente):
    from pathlib import Path
    exemplo = Path(__file__).resolve().parents[2] / "data" / "exemplos" / "cenarios_exemplo.json"
    r = cliente.post("/api/scenarios/import",
                     files={"arquivo": (exemplo.name, exemplo.read_bytes(), "application/json")}).json()
    assert r["erros"] == [] and r["importados"] == 6
    tipos = {c["nome"]: c["tipo"] for c in cliente.get("/api/scenarios").json()}
    assert tipos["Girrotinho: Malphite nv. 11, time AP"] == "borda"  # contra AP, tudo em Vida
    assert tipos["Exemplo do enunciado (equilibrado)"] == "interior"


# ------------------------------------------------------------- dados do jogo
def test_endpoints_de_dados(cliente):
    assert len(cliente.get("/api/champions").json()) == 173
    m = cliente.get("/api/champions/Malphite?nivel=18").json()
    assert m["H0"] == pytest.approx(665 + 104 * 17)
    assert cliente.get("/api/gold-values").json()["c_A"] == 20
    assert any(i["nome"] == "Cristal de Rubi" for i in cliente.get("/api/items").json())
