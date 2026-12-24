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
    DOCKER_BUILDKIT = "0"
    IMAGEM = "kalymos-fornax:${env.BRANCH_NAME}-${env.BUILD_NUMBER}"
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
          docker tag "$IMAGEM" kalymos-fornax:latest
        '''
      }
    }

    stage('Scan de vulnerabilidade') {
      steps {
        sh '''
          set -e +x
          ESC=$(printf "\\033"); VERDE="${ESC}[32m"; VERMELHO="${ESC}[31m"; RESET="${ESC}[0m"
          echo "INFO: escaneando $IMAGEM com Grype"
          if grype "docker:$IMAGEM" --scope squashed --only-fixed --fail-on critical -o table; then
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
        withCredentials([string(credentialsId: 'fornax-pg-senha', variable: 'TCC_PG_SENHA')]) {
          sh '''
            set -e +x
            ESC=$(printf "\\033"); VERDE="${ESC}[32m"; VERMELHO="${ESC}[31m"; RESET="${ESC}[0m"

            echo "INFO: verificando saúde do postgres"
            PG_STATUS=$(docker inspect --format="{{.State.Health.Status}}" pub-coldstart-postgres-1 2>/dev/null || echo "ausente")
            if [ "$PG_STATUS" != "healthy" ]; then
              echo "${VERMELHO}ERRO:${RESET} pub-coldstart-postgres-1 não está healthy (status: $PG_STATUS)"
              exit 1
            fi
            echo "${VERDE}OK:${RESET} postgres saudável"

            if docker inspect pub-tcc-pipeline-1 >/dev/null 2>&1; then
              echo "INFO: guardando container anterior como fallback"
              docker rm -f pub-tcc-pipeline-1-anterior >/dev/null 2>&1 || true
              docker stop pub-tcc-pipeline-1 >/dev/null
              docker network disconnect pub-coldstart pub-tcc-pipeline-1 >/dev/null 2>&1 || true
              docker rename pub-tcc-pipeline-1 pub-tcc-pipeline-1-anterior
            else
              echo "INFO: nenhum container anterior: primeiro deploy via Jenkins"
            fi

            echo "INFO: criando container novo a partir de $IMAGEM"
            docker create \\
              --name pub-tcc-pipeline-1 \\
              --label kalymos.zona=publica \\
              --cgroup-parent magellan.slice \\
              --read-only \\
              --cap-drop ALL \\
              --security-opt no-new-privileges:true \\
              --restart unless-stopped \\
              --network pub-coldstart \\
              -e TCC_PG_SENHA="$TCC_PG_SENHA" \\
              -v /home/admin/magellan/apps/coldstart/pipeline/data:/app/data:ro \\
              -v /home/admin/magellan/apps/coldstart/pipeline/configuracao.yaml:/app/configuracao.yaml:ro \\
              --tmpfs /tmp \\
              --memory 4g \\
              --cpus 5 \\
              --pids-limit 200 \\
              "$IMAGEM" > /dev/null

            echo "INFO: iniciando container"
            docker start pub-tcc-pipeline-1 > /dev/null
            echo "${VERDE}OK:${RESET} container no ar, versão anterior preservada até o health check passar"
          '''
        }
      }
      post {
        failure {
          sh '''
            set -e +x
            ESC=$(printf "\\033"); VERDE="${ESC}[32m"; AMARELO="${ESC}[33m"; RESET="${ESC}[0m"
            echo "ALERTA: falha ao criar/iniciar o container novo, revertendo pro anterior"
            docker rm -f pub-tcc-pipeline-1 >/dev/null 2>&1 || true
            if docker inspect pub-tcc-pipeline-1-anterior >/dev/null 2>&1; then
              docker rename pub-tcc-pipeline-1-anterior pub-tcc-pipeline-1
              docker network connect pub-coldstart pub-tcc-pipeline-1 >/dev/null 2>&1 || true
              docker start pub-tcc-pipeline-1 >/dev/null
              echo "${VERDE}OK:${RESET} rollback concluído, versão anterior está no ar"
            else
              echo "${AMARELO}ALERTA:${RESET} sem versão anterior, serviço ficou fora do ar"
            fi
          '''
        }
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
          echo "INFO: removendo imagens antigas do kalymos-fornax (mantendo as 3 mais recentes)"
          antigas=$(docker images kalymos-fornax --format "{{.Tag}}" \
            | grep "^main-" \
            | sort -t- -k2 -n -r \
            | tail -n +4)
          if [ -z "$antigas" ]; then
            echo "   nada pra remover"
          else
            for tag in $antigas; do
              echo "   removendo kalymos-fornax:$tag"
              docker rmi "kalymos-fornax:$tag" >/dev/null 2>&1 || true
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
      echo "\u001B[31mERRO:\u001B[0m KALYMOS_FORNAX_DEPLOY_FALHOU build=${env.BUILD_NUMBER} branch=${env.BRANCH_NAME}"
    }
    always {
      cleanWs()
    }
  }
}
