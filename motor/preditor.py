"""Preditor baseado em RandomForest com deteccao de aleatoriedade."""

import numpy as np
from sklearn.ensemble import RandomForestRegressor


class PreditorDeProximaChegada:
    """Estima o intervalo ate a proxima requisicao com base no historico."""

    def __init__(
        self,
        numero_de_arvores: int = 100,
        tamanho_minimo_do_historico: int = 10,
        tamanho_da_janela_de_features: int = 5,
        limiar_de_autocorrelacao: float = 0.02,
        limiar_de_coeficiente_de_variacao: float = 4.0,
        tamanho_maximo_do_historico_de_treino: int = 50,
    ):
        self.modelo = RandomForestRegressor(
            n_estimators=numero_de_arvores,
            random_state=42,
        )
        self.modelo_treinado = False
        self.limiar_de_autocorrelacao = limiar_de_autocorrelacao
        self.limiar_de_coeficiente_de_variacao = limiar_de_coeficiente_de_variacao
        self.tamanho_da_janela_de_features = tamanho_da_janela_de_features
        self.tamanho_minimo_do_historico = tamanho_minimo_do_historico
        self.tamanho_maximo_do_historico_de_treino = tamanho_maximo_do_historico_de_treino
        self.carga_e_aleatoria = False

    def _extrair_features(
        self,
        chegadas_contexto: list[float],
        intervalos: list[float],
        indice: int,
    ) -> list[float]:
        """Extrai features de uma posicao do historico de intervalos.

        `chegadas_contexto` e a lista de instantes absolutos alinhada com
        `intervalos` (chegadas_contexto[i+1] - chegadas_contexto[i] ==
        intervalos[i]) -- usada so pra derivar hora_do_dia e a contagem na
        ultima hora, nao pra reconstruir o lag em si (esse continua vindo so
        de `intervalos`, como antes).

        hora_do_dia e contagem_na_ultima_hora: features que o pre-projeto
        (secao 7) promete desde a redacao original ("expandido
        progressivamente para incluir hora do dia e contagem de eventos na
        ultima hora") e que nunca tinham sido implementadas -- achado real
        da auditoria de 08/11/2026, corrigido aqui antes do grid principal
        avancar significativamente (estava em <1% quando isso foi achado).
        """
        janela = self.tamanho_da_janela_de_features
        inicio = max(0, indice - janela + 1)
        intervalos_recentes = intervalos[inicio:indice + 1]
        while len(intervalos_recentes) < janela:
            intervalos_recentes.insert(0, 0.0)
        media = np.mean(intervalos_recentes)
        desvio = np.std(intervalos_recentes)
        minimo = min(intervalos_recentes)
        maximo = max(intervalos_recentes)

        instante_atual = chegadas_contexto[indice + 1]
        hora_do_dia = (instante_atual % 86400.0) / 3600.0
        contagem_na_ultima_hora = float(sum(
            1 for t in chegadas_contexto[:indice + 2]
            if instante_atual - 3600.0 <= t <= instante_atual
        ))

        return [
            *intervalos_recentes,
            float(media),
            float(desvio),
            float(minimo),
            float(maximo),
            hora_do_dia,
            contagem_na_ultima_hora,
        ]

    # Nomes das features na mesma ordem que _extrair_features retorna --
    # usado por obter_importancia_das_features() pra reportar a importancia
    # nativa do RandomForest por nome, nao so por indice (pre-projeto, secao
    # 8, item 3: "o trabalho reportara a importancia relativa de cada
    # feature").
    def _nomes_das_features(self) -> list[str]:
        lags = [f"lag_{i + 1}" for i in range(self.tamanho_da_janela_de_features)]
        return lags + ["media", "desvio", "minimo", "maximo", "hora_do_dia", "contagem_na_ultima_hora"]

    def obter_importancia_das_features(self) -> dict[str, float] | None:
        """Retorna {nome_da_feature: importancia}, ou None se o modelo ainda
        nao foi treinado. Usa o indice nativo do RandomForest
        (feature_importances_), exatamente como o pre-projeto especifica."""
        if not self.modelo_treinado:
            return None
        importancias = self.modelo.feature_importances_
        return dict(zip(self._nomes_das_features(), (float(v) for v in importancias)))

    def _calcular_intervalos(self, chegadas: list[float]) -> list[float]:
        return [
            chegadas[indice] - chegadas[indice - 1]
            for indice in range(1, len(chegadas))
        ]

    def _detectar_aleatoriedade(self, intervalos: list[float]) -> bool:
        """Verifica se os intervalos nao apresentam padrao previsivel.
        Ambos os criterios precisam ser satisfeitos simultaneamente:
        variancia muito alta E ausencia de autocorrelacao."""
        if len(intervalos) < 20:
            return False
        media = np.mean(intervalos)
        if media <= 0:
            return False
        coeficiente_de_variacao = np.std(intervalos) / media
        ultimos = intervalos[-20:]
        autocorrelacao = np.corrcoef(ultimos[:-1], ultimos[1:])[0, 1]
        variancia_muito_alta = coeficiente_de_variacao > self.limiar_de_coeficiente_de_variacao
        sem_autocorrelacao = abs(autocorrelacao) < self.limiar_de_autocorrelacao
        return variancia_muito_alta and sem_autocorrelacao

    def treinar(self, chegadas: list[float]) -> None:
        """Treina o modelo com os intervalos mais recentes do historico.

        Limitar a uma janela deslizante evita que o custo de cada retreino
        cresça com o tamanho total do historico (o que tornaria o custo
        acumulado da simulacao quadratico no numero de chegadas).
        """
        chegadas_janela = chegadas[-(self.tamanho_maximo_do_historico_de_treino + 1):]
        intervalos_completos = self._calcular_intervalos(chegadas_janela)
        if len(intervalos_completos) < self.tamanho_minimo_do_historico:
            return
        intervalos = intervalos_completos
        chegadas_contexto = chegadas_janela
        self.carga_e_aleatoria = self._detectar_aleatoriedade(intervalos)
        if self.carga_e_aleatoria:
            self.modelo_treinado = False
            return
        features = []
        alvos = []
        janela = self.tamanho_da_janela_de_features
        for indice in range(janela, len(intervalos)):
            vetor = self._extrair_features(chegadas_contexto, intervalos, indice - 1)
            features.append(vetor)
            alvos.append(intervalos[indice])
        if len(features) < 5:
            return
        matriz_features = np.array(features)
        vetor_alvos = np.array(alvos)
        self.modelo.fit(matriz_features, vetor_alvos)
        self.modelo_treinado = True

    def prever(self, chegadas: list[float], instante_atual: float) -> float | None:
        """Retorna o instante previsto da proxima chegada, ou None se nao conseguir."""
        chegadas_janela = chegadas[-(self.tamanho_maximo_do_historico_de_treino + 1):]
        intervalos = self._calcular_intervalos(chegadas_janela)
        if len(intervalos) < self.tamanho_minimo_do_historico:
            return None
        if not self.modelo_treinado:
            self.treinar(chegadas)
            if not self.modelo_treinado:
                return None
        vetor = self._extrair_features(chegadas_janela, intervalos, len(intervalos) - 1)
        intervalo_previsto = float(self.modelo.predict([vetor])[0])
        if intervalo_previsto <= 0:
            return None
        return instante_atual + intervalo_previsto


class PreditorMediaMovel:
    """Estima o proximo intervalo usando media movel simples dos ultimos N intervalos."""

    def __init__(self, tamanho_da_janela: int = 10):
        self.tamanho_da_janela = tamanho_da_janela

    def prever(self, chegadas: list[float], instante_atual: float) -> float | None:
        if len(chegadas) < 3:
            return None
        chegadas_janela = chegadas[-(self.tamanho_da_janela + 1):]
        intervalos = [
            chegadas_janela[i] - chegadas_janela[i - 1]
            for i in range(1, len(chegadas_janela))
        ]
        janela = intervalos[-self.tamanho_da_janela:]
        media = sum(janela) / len(janela)
        if media <= 0:
            return None
        return instante_atual + media


class PreditorRegressaoLinear:
    """Estima o proximo intervalo ajustando uma reta aos intervalos recentes."""

    def __init__(self, tamanho_da_janela: int = 20):
        self.tamanho_da_janela = tamanho_da_janela

    def prever(self, chegadas: list[float], instante_atual: float) -> float | None:
        if len(chegadas) < 4:
            return None
        chegadas_janela = chegadas[-(self.tamanho_da_janela + 1):]
        intervalos = [
            chegadas_janela[i] - chegadas_janela[i - 1]
            for i in range(1, len(chegadas_janela))
        ]
        janela = intervalos[-self.tamanho_da_janela:]
        if len(janela) < 3:
            return None
        indices = np.arange(len(janela), dtype=float)
        valores = np.array(janela)
        media_x = float(np.mean(indices))
        media_y = float(np.mean(valores))
        numerador = np.sum((indices - media_x) * (valores - media_y))
        denominador = np.sum((indices - media_x) ** 2)
        if denominador == 0:
            return instante_atual + media_y
        inclinacao = float(numerador / denominador)
        intercepto = media_y - inclinacao * media_x
        proximo_intervalo = inclinacao * len(janela) + intercepto
        if proximo_intervalo <= 0:
            return None
        return instante_atual + proximo_intervalo


def criar_funcao_de_previsao(modelo: str = "random_forest") -> tuple:
    """Retorna uma funcao de previsao e o preditor para uso nas estrategias."""
    if modelo == "media_movel":
        preditor = PreditorMediaMovel()

        def funcao_media_movel(
            historico_de_chegadas: list[float],
            instante_atual: float,
        ) -> float | None:
            return preditor.prever(historico_de_chegadas, instante_atual)

        return funcao_media_movel, preditor

    if modelo == "regressao_linear":
        preditor = PreditorRegressaoLinear()

        def funcao_regressao_linear(
            historico_de_chegadas: list[float],
            instante_atual: float,
        ) -> float | None:
            return preditor.prever(historico_de_chegadas, instante_atual)

        return funcao_regressao_linear, preditor

    preditor = PreditorDeProximaChegada()

    def funcao_de_previsao(
        historico_de_chegadas: list[float],
        instante_atual: float,
    ) -> float | None:
        # Retreina a cada requisicao, conforme o pre-projeto ("retreinado de
        # forma incremental apos cada requisicao") -- a janela deslizante de
        # W=50 (tamanho_maximo_do_historico_de_treino) e o que mantem esse
        # retreino barato, nao espacar as chamadas.
        preditor.treinar(historico_de_chegadas)
        return preditor.prever(historico_de_chegadas, instante_atual)

    return funcao_de_previsao, preditor
