// Ideon CD pipeline. Needs on the agent: docker, kubectl (kubeconfig credential 'ideon-kubeconfig'), git, python3.
// Setup notes: jenkins/README (docker-compose.yml in jenkins/) and docs/known-limits.md.
pipeline {
  agent any
  options {
    timestamps()
    disableConcurrentBuilds()
    timeout(time: 60, unit: 'MINUTES')
  }
  environment {
    REGISTRY  = "${params.REGISTRY ?: 'localhost:5000'}"
    NAMESPACE = 'idea-validator'
    SERVICES  = 'gateway verdict tool-layer kb agents scorer orchestrator agentops scouts ui'
    KUBECONFIG = credentials('ideon-kubeconfig')   // "Secret file" credential
  }
  parameters {
    string(name: 'REGISTRY', defaultValue: 'localhost:5000', description: 'Image registry the cluster can pull from')
    booleanParam(name: 'RUN_EVAL', defaultValue: false, description: 'Also run the full evaluation stage (always runs on the nightly trigger)')
  }
  triggers {
    pollSCM('H/5 * * * *')
    cron('H 2 * * *')
  }
  stages {
    stage('Checkout') {
      steps {
        checkout scm
        script {
          env.TAG = sh(returnStdout: true, script: 'git rev-parse --short=12 HEAD').trim()
        }
        echo "Building commit ${env.TAG}"
      }
    }
    stage('Build & tag by commit SHA') {
      steps {
        sh 'IDEON_TAG=${TAG} bash ./scripts/build_images.sh ${REGISTRY}'
        sh 'docker build -f eval/Dockerfile -t ${REGISTRY}/ideon-eval:${TAG} .'
      }
    }
    stage('Push') {
      steps {
        sh 'bash ./scripts/push_images.sh ${TAG} ${REGISTRY}'
      }
    }
    stage('Deploy') {
      steps {
        sh '''
          set -eu
          kubectl apply -f k8s/00-namespace.yaml
          bash ./scripts/k8s_create_secrets.sh          # creates only if missing; never overwrites existing secrets
          kubectl apply -f k8s/                    # secrets/ and jobs/ are sub-directories and are NOT applied
          # no `|| true`: a failing set image fails the build and triggers the rollback below
          for svc in ${SERVICES}; do
            kubectl set image deploy/${svc} ${svc}=${REGISTRY}/ideon-${svc}:${TAG} -n ${NAMESPACE}
          done
          for svc in ${SERVICES}; do
            kubectl rollout status deploy/${svc} -n ${NAMESPACE} --timeout=240s
          done
        '''
      }
    }
    stage('Smoke test') {
      steps {
        sh 'bash ./scripts/smoke_test.sh'
      }
    }
    stage('Full evaluation') {
      when {
        anyOf {
          triggeredBy 'TimerTrigger'
          expression { return params.RUN_EVAL }
        }
      }
      steps {
        sh '''
          set -eu
          kubectl delete job ideon-eval -n ${NAMESPACE} --ignore-not-found
          sed "s#ideon/ideon-eval:dev#${REGISTRY}/ideon-eval:${TAG}#" k8s/jobs/eval-job.yaml | kubectl apply -f -
          bash ./scripts/check_eval.sh
        '''
      }
    }
  }
  post {
    failure {
      echo 'Pipeline failed: rolling back every deployment that has a previous revision'
      sh '''
        for svc in ${SERVICES}; do
          kubectl rollout undo deploy/${svc} -n ${NAMESPACE} || echo "no previous revision for ${svc}"
        done
      '''
    }
    always {
      archiveArtifacts artifacts: 'eval/results/nightly_*.json', allowEmptyArchive: true
    }
  }
}
