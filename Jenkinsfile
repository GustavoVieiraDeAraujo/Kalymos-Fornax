pipeline {
  agent any

  options {
    ansiColor('xterm')
    timestamps()
    timeout(time: 15, unit: 'MINUTES')
    disableConcurrentBuilds()
    buildDiscarder(logRotator(numToKeepStr: '20'))
  }

  environment {
    IMAGEM = "tcc-pipeline:${env.BRANCH_NAME}-${env.BUILD_NUMBER}"
    MAGELLAN = "/home/admin/magellan"
  }

  stages {
    stage('Checkout') {
      steps {
        echo "INFO: branch ${env.BRANCH_NAME} · build #${env.BUILD_NUMBER}"
        sh '''
          set -e +x
          git log -1 --pretty=format:"   commit %h: %s (%an)%n"
        '''
      }
    }

    stage('Sincronizar com Gitea') {
      when { branch 'main' }
      steps {
        withCredentials([usernamePassword(credentialsId: 'gitea-token', usernameVariable: 'GITEA_USER', passwordVariable: 'GITEA_TOKEN')]) {
          sh '''
            set -e +x
            ESC=$(printf "\\033"); VERDE="${ESC}[32m"; AMARELO="${ESC}[33m"; RESET="${ESC}[0m"
            if git push "http://${GITEA_USER}:${GITEA_TOKEN}@docker-gitea-1:3000/admin/Cold-Start-Serveless-Pipeline.git" HEAD:main --force; then
              echo "${VERDE}OK:${RESET} Gitea atualizado com o estado atual do GitHub"
            else
              echo "${AMARELO}ALERTA:${RESET} nao consegui sincronizar com o Gitea (nao interrompe o deploy)"
            fi
          '''
        }
      }
    }

    stage('Testes') {
      steps {
        echo "INFO: rodando a suíte de testes"
        sh '''
          set -e +x
          ESC=$(printf "\\033"); VERDE="${ESC}[32m"; RESET="${ESC}[0m"
          docker build --target test -t "$IMAGEM-test" ./
          docker rmi "$IMAGEM-test" >/dev/null 2>&1 || true
          echo "${VERDE}OK:${RESET} testes passaram"
        '''
      }
    }

    stage('Build da imagem') {
      steps {
        echo "INFO: buildando ${IMAGEM}"
        sh '''
          set -e +x
          ESC=$(printf "\\033"); VERDE="${ESC}[32m"; RESET="${ESC}[0m"
          docker build --target producao -t "$IMAGEM" ./
          echo "${VERDE}OK:${RESET} imagem construída: $IMAGEM"
        '''
      }
    }

    stage('Scan de vulnerabilidade') {
      steps {
        sh '''
          set -e +x
          ESC=$(printf "\\033"); VERDE="${ESC}[32m"; VERMELHO="${ESC}[31m"; RESET="${ESC}[0m"
          echo "INFO: escaneando $IMAGEM com Grype"
          if grype "docker:$IMAGEM" --scope squashed --fail-on critical -o table; then
            echo "${VERDE}OK:${RESET} nenhuma vulnerabilidade critical"
          else
            echo "${VERMELHO}ERRO:${RESET} vulnerabilidade critical encontrada: ver tabela acima"
            exit 1
          fi
        '''
      }
    }

    stage('Deploy Producao') {
      when { branch 'main' }
      steps {
        sh '''
          set -e +x
          ESC=$(printf "\\033"); VERDE="${ESC}[32m"; RESET="${ESC}[0m"

          echo "INFO: taggeando como latest para o compose usar"
          docker tag "$IMAGEM" tcc-pipeline:latest

          echo "INFO: subindo container via compose (mantém hardening e redes)"
          cd "$MAGELLAN"
          docker compose -f docker-compose-publico.yml up -d --no-deps --no-build tcc-pipeline

          echo "${VERDE}OK:${RESET} container iniciado"
        '''
      }
    }

    stage('Health check') {
      when { branch 'main' }
      steps {
        sh '''
          set -e +x
          ESC=$(printf "\\033"); VERDE="${ESC}[32m"; VERMELHO="${ESC}[31m"; RESET="${ESC}[0m"
          echo "INFO: verificando se o container se manteve no ar por 15s"
          sleep 15
          STATUS=$(docker inspect --format="{{.State.Status}}" pub-tcc-pipeline-1 2>/dev/null || echo "ausente")
          if [ "$STATUS" = "running" ]; then
            echo "${VERDE}OK:${RESET} container em execução"
          else
            echo "${VERMELHO}ERRO:${RESET} container parou inesperadamente (status: $STATUS)"
            docker logs --tail 30 pub-tcc-pipeline-1 || true
            exit 1
          fi
        '''
      }
    }

    stage('Limpeza') {
      when { branch 'main' }
      steps {
        sh '''
          set -e +x
          echo "INFO: removendo imagens antigas do tcc-pipeline (mantendo as 3 mais recentes)"
          antigas=$(docker images tcc-pipeline --format "{{.Tag}}" \
            | grep "^main-" \
            | sort -t- -k2 -n -r \
            | tail -n +4)
          if [ -z "$antigas" ]; then
            echo "   nada pra remover"
          else
            for tag in $antigas; do
              echo "   removendo tcc-pipeline:$tag"
              docker rmi "tcc-pipeline:$tag" >/dev/null 2>&1 || true
            done
          fi
        '''
      }
    }
  }

  post {
    success {
      echo "\u001B[32mOK:\u001B[0m deploy concluído: ${IMAGEM} rodando"
    }
    failure {
      echo "\u001B[31mERRO:\u001B[0m TCC_PIPELINE_DEPLOY_FALHOU build=${env.BUILD_NUMBER} branch=${env.BRANCH_NAME}"
    }
    always {
      cleanWs()
    }
  }
}
