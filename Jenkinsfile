pipeline {
  agent any
  environment {
    TAG = "${env.GIT_COMMIT.take(7)}"
    REGISTRY = "localhost:5000"
    NAMESPACE = "idea-validator"
  }
  triggers {
    pollSCM('H/2 * * * *')
    cron('H 2 * * *')
  }
  stages {
    stage('Build & Tag') {
      steps {
        sh '''
          for svc in gateway verdict tool-layer kb agents scorer orchestrator agentops scouts ui; do
            docker build -t ${REGISTRY}/ideon-${svc}:${TAG} -f services/${svc}/Dockerfile .
          done
        '''
      }
    }
    stage('Push') {
      steps {
        sh './scripts/push_images.sh ${TAG} ${REGISTRY}'
      }
    }
    stage('Deploy') {
      steps {
        sh '''
          kubectl apply -f k8s/namespace.yaml
          kubectl apply -f k8s/
          for svc in gateway verdict tool-layer kb agents scorer orchestrator agentops scouts ui; do
            kubectl set image deploy/${svc} ${svc}=${REGISTRY}/ideon-${svc}:${TAG} -n ${NAMESPACE} || true
          done
          kubectl rollout status deploy/gateway -n ${NAMESPACE} --timeout=120s
        '''
      }
    }
    stage('Smoke Test') {
      steps {
        sh './scripts/smoke_test.sh'
      }
    }
    stage('Nightly Evaluation') {
      when { triggeredBy 'TimerTrigger' }
      steps {
        sh 'kubectl apply -f k8s/job-eval.yaml && ./scripts/check_eval.sh'
      }
    }
  }
  post {
    failure {
      echo 'Pipeline failed — rolling back gateway and stopping promotion'
      sh 'kubectl rollout undo deploy/gateway -n ${NAMESPACE} || true'
    }
  }
}
