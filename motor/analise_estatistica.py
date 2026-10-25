"""Testes estatisticos para comparacao entre estrategias e analise de sensibilidade."""

import numpy as np
from itertools import combinations
from scipy import stats


def aplicar_friedman(matriz_de_resultados: dict[str, list[float]]) -> dict:
    """Aplica o teste de Friedman para comparar multiplas estrategias pareadas.

    Recebe um dicionario {estrategia: [valor_semente_1, valor_semente_2, ...]}.
    Todas as listas devem ter o mesmo tamanho (uma observacao por semente).
    """
    nomes = list(matriz_de_resultados.keys())
    grupos = [matriz_de_resultados[nome] for nome in nomes]
    if len(grupos) < 3:
        return {"estatistica": 0.0, "valor_p": 1.0, "significativo": False, "nomes": nomes}
    estatistica, valor_p = stats.friedmanchisquare(*grupos)
    return {
        "estatistica": float(estatistica),
        "valor_p": float(valor_p),
        "significativo": bool(valor_p < 0.05),
        "nomes": nomes,
    }


def aplicar_nemenyi(matriz_de_resultados: dict[str, list[float]], alfa: float = 0.05) -> dict:
    """Pos-hoc de Nemenyi para identificar quais pares de estrategias diferem.

    Calcula os ranks medios e a diferenca critica (CD) para o nivel de significancia dado.
    """
    nomes = list(matriz_de_resultados.keys())
    numero_de_grupos = len(nomes)
    numero_de_blocos = len(next(iter(matriz_de_resultados.values())))

    matriz = np.array([matriz_de_resultados[nome] for nome in nomes]).T
    ranks = np.zeros_like(matriz, dtype=float)
    for linha in range(matriz.shape[0]):
        ranks[linha] = stats.rankdata(matriz[linha])

    ranks_medios = ranks.mean(axis=0)

    valores_criticos_q = {
        2: 1.960, 3: 2.343, 4: 2.569, 5: 2.728,
        6: 2.850, 7: 2.949, 8: 3.031, 9: 3.102, 10: 3.164,
    }
    valor_q = valores_criticos_q.get(numero_de_grupos, 3.164)
    diferenca_critica = valor_q * np.sqrt(numero_de_grupos * (numero_de_grupos + 1) / (6.0 * numero_de_blocos))

    pares_significativos = []
    for i, j in combinations(range(numero_de_grupos), 2):
        diferenca = abs(ranks_medios[i] - ranks_medios[j])
        if diferenca > diferenca_critica:
            pares_significativos.append({
                "par": (nomes[i], nomes[j]),
                "diferenca_de_ranks": float(diferenca),
                "significativo": True,
            })
        else:
            pares_significativos.append({
                "par": (nomes[i], nomes[j]),
                "diferenca_de_ranks": float(diferenca),
                "significativo": False,
            })

    return {
        "ranks_medios": {nome: float(rank) for nome, rank in zip(nomes, ranks_medios)},
        "diferenca_critica": float(diferenca_critica),
        "pares": pares_significativos,
    }


def delta_de_cliff(grupo_a: list[float], grupo_b: list[float]) -> dict:
    """Calcula o delta de Cliff (tamanho de efeito nao parametrico) entre dois grupos."""
    array_a = np.array(grupo_a)
    array_b = np.array(grupo_b)
    tamanho_a = len(array_a)
    tamanho_b = len(array_b)
    if tamanho_a == 0 or tamanho_b == 0:
        return {"delta": 0.0, "magnitude": "insignificante"}

    contagem = 0.0
    for valor_a in array_a:
        for valor_b in array_b:
            if valor_a > valor_b:
                contagem += 1.0
            elif valor_a < valor_b:
                contagem -= 1.0

    delta = contagem / (tamanho_a * tamanho_b)
    valor_absoluto = abs(delta)
    if valor_absoluto < 0.147:
        magnitude = "insignificante"
    elif valor_absoluto < 0.33:
        magnitude = "pequeno"
    elif valor_absoluto < 0.474:
        magnitude = "medio"
    else:
        magnitude = "grande"

    return {"delta": float(delta), "magnitude": magnitude}


def triagem_de_morris(
    funcao_objetivo,
    limites_dos_parametros: dict[str, tuple[float, float]],
    numero_de_trajetorias: int = 20,
    numero_de_niveis: int = 4,
    semente: int = 42,
) -> dict[str, dict]:
    """Aplica o metodo de Morris (Elementary Effects) para analise de sensibilidade.

    A funcao_objetivo recebe um dicionario {nome_parametro: valor} e retorna um float.
    limites_dos_parametros: {nome: (minimo, maximo)} para cada parametro.
    """
    gerador = np.random.RandomState(semente)
    nomes = list(limites_dos_parametros.keys())
    numero_de_parametros = len(nomes)
    delta = 1.0 / (numero_de_niveis - 1)

    efeitos: dict[str, list[float]] = {nome: [] for nome in nomes}

    for _ in range(numero_de_trajetorias):
        ponto_base = gerador.randint(0, numero_de_niveis, size=numero_de_parametros) * delta
        ponto_base = np.clip(ponto_base, 0.0, 1.0)
        ordem = gerador.permutation(numero_de_parametros)

        ponto_atual = ponto_base.copy()
        parametros_atuais = _normalizado_para_real(ponto_atual, nomes, limites_dos_parametros)
        valor_atual = funcao_objetivo(parametros_atuais)

        for indice_parametro in ordem:
            ponto_novo = ponto_atual.copy()
            if ponto_novo[indice_parametro] + delta <= 1.0:
                ponto_novo[indice_parametro] += delta
            else:
                ponto_novo[indice_parametro] -= delta
            parametros_novos = _normalizado_para_real(ponto_novo, nomes, limites_dos_parametros)
            valor_novo = funcao_objetivo(parametros_novos)
            efeito_elementar = (valor_novo - valor_atual) / delta
            efeitos[nomes[indice_parametro]].append(efeito_elementar)
            ponto_atual = ponto_novo
            valor_atual = valor_novo

    resultados = {}
    for nome in nomes:
        valores = np.array(efeitos[nome])
        resultados[nome] = {
            "mu_estrela": float(np.mean(np.abs(valores))),
            "mu": float(np.mean(valores)),
            "sigma": float(np.std(valores)),
        }

    return resultados


def _normalizado_para_real(
    ponto: np.ndarray,
    nomes: list[str],
    limites: dict[str, tuple[float, float]],
) -> dict[str, float]:
    """Converte ponto normalizado [0,1] para valores reais dentro dos limites."""
    resultado = {}
    for indice, nome in enumerate(nomes):
        minimo, maximo = limites[nome]
        resultado[nome] = minimo + ponto[indice] * (maximo - minimo)
    return resultado


def calcular_intervalo_de_confianca_bootstrap(
    valores: list[float],
    nivel_de_confianca: float = 0.95,
    numero_de_reamostras: int = 10000,
    semente: int = 42,
) -> dict:
    """Calcula intervalo de confianca via bootstrap para a media."""
    gerador = np.random.RandomState(semente)
    array = np.array(valores)
    medias_bootstrap = np.array([
        np.mean(gerador.choice(array, size=len(array), replace=True))
        for _ in range(numero_de_reamostras)
    ])
    alfa = (1.0 - nivel_de_confianca) / 2.0
    limite_inferior = float(np.percentile(medias_bootstrap, 100 * alfa))
    limite_superior = float(np.percentile(medias_bootstrap, 100 * (1 - alfa)))
    return {
        "media": float(np.mean(array)),
        "limite_inferior": limite_inferior,
        "limite_superior": limite_superior,
        "nivel_de_confianca": nivel_de_confianca,
    }
