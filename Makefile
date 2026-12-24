PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python)
IMAGE_NAME=verbboard
CONTAINER_NAME=verbboard
HOST_PORT?=8001
CONTAINER_PORT=8080

GCP_REGION=us-east1
GCP_SERVICE=verbboard
GCP_STAGE_SERVICE=verbboard-stage
GCP_REPOSITORY=verbboard
GCP_PROJECT?=knotmem26

# One audio bucket for every environment (stage, prod, local): keys are content-addressed, so sharing is safe.
AUDIO_BUCKET_PROD=verbboard-audio-prod

PREVIEW_DOMAIN=preview.verbboard.com
STAGE_URL="https://stage.verbboard.com"
PROD_URL="https://verbboard.com"

GCP_RUNTIME_SERVICE_ACCOUNT?=$(shell gcloud projects describe $(GCP_PROJECT) --format='value(projectNumber)')-compute@developer.gserviceaccount.com

IMAGE_TAG=$(shell git rev-parse --short HEAD)
GCP_IMAGE=$(GCP_REGION)-docker.pkg.dev/$(GCP_PROJECT)/$(GCP_REPOSITORY)/$(IMAGE_NAME):$(IMAGE_TAG)

COMMON_ENV_VARS=GOOGLE_CLOUD_PROJECT=$(GCP_PROJECT)
STAGE_SECRETS=FIREBASE_WEB_CONFIG_JSON=verbboard-firebase-web-config-stage:latest,ADMIN_SECRET=verbboard-admin-secret:latest,ANTHROPIC_API_KEY=verbboard-anthropic-api-key:latest,ANALYTICS_EXCLUDED_EMAILS=verbboard-analytics-excluded-emails:latest
# Persona review trigger (issue #142): weekly Cloud Scheduler job -> /internal/persona-review on prod, a Cloud
# Monitoring log alert emails the owner when a review is due. The optional GitHub issue needs the Secret Manager
# secret GITHUB_ISSUES_TOKEN (fine-grained token, Issues read/write on this repo only); it is attached to prod only
# once that secret exists, so a deploy never fails on a missing secret.
PERSONA_REVIEW_REPO?=katyanotkin/verbboard
PERSONA_REVIEW_SECRET=GITHUB_ISSUES_TOKEN
COMMA:=,
PERSONA_REVIEW_SA_NAME=verbboard-persona-review
PERSONA_REVIEW_SA=$(PERSONA_REVIEW_SA_NAME)@$(GCP_PROJECT).iam.gserviceaccount.com
PERSONA_REVIEW_JOB=verbboard-persona-review
PERSONA_REVIEW_SCHEDULE?=0 8 * * 1
PERSONA_REVIEW_ALERT_NAME=verbboard-persona-review-due
PROD_SERVICE_URL=$(shell gcloud run services describe $(GCP_SERVICE) --region $(GCP_REGION) --project $(GCP_PROJECT) --format='value(status.url)' 2>/dev/null)
PROD_SECRETS=FIREBASE_WEB_CONFIG_JSON=verbboard-firebase-web-config:latest,ADMIN_SECRET=verbboard-admin-secret:latest,ANTHROPIC_API_KEY=verbboard-anthropic-api-key:latest,ANALYTICS_EXCLUDED_EMAILS=verbboard-analytics-excluded-emails:latest$(if $(shell gcloud secrets describe $(PERSONA_REVIEW_SECRET) --project $(GCP_PROJECT) --format='value(name)' 2>/dev/null),$(COMMA)GITHUB_ISSUES_TOKEN=$(PERSONA_REVIEW_SECRET):latest)

.DEFAULT_GOAL := help

.PHONY: help \
	local-run local-refresh local-dev \
	docker-build docker-run docker-stop docker-rm docker-dev docker-url \
	gcp-check gcp-login gcp-auth \
	gcp-image gcp-open gcp-open-stage gcp-open-prod \
	gcp-release-prod gcp-deploy-stage gcp-promote-stage-to-prod \
	gcp-map-stage gcp-map-prod gcp-domain-status \
	gcp-ensure-bucket gcp-grant-bucket-writer \
	audit-examples audit-en audit-ru audit-he audit-es audit-verb-ids retention persona-review-dry-run persona-publish gcp-setup-persona-review \
	lint test test-unit test-unit-fast \
	test-e2e-local test-e2e-stage test-e2e-parallel \
	test-demand test-progress-stage test-progress-prod \
	test-qatp-stage \
	smoke-nav-local smoke-nav-stage validate-stage \
	gcp-map-preview gcp-preview-domain-status gcp-unmap-preview \
	firebase-deploy-hosting firebase-deploy-firestore firestore-drift gcp-grant-firebase-hosting-admin gcp-grant-firestore-deploy \
	gcp-update-secrets-stage gcp-update-secrets-prod \
	cache-audio-prod \
	audit-audio-prod \
	check-anthropic-credit \
	replay-failed-demand \
	clean-audio-prod \
	docker-tag

## Show available commands
help:
	@echo ""
	@echo "VerbBoard commands"
	@echo ""
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  %-18s %s\n", $$1, $$2}'
	@echo ""
	@echo "Examples:"
	@echo "  make local-dev"
	@echo "  make docker-dev"
	@echo "  make docker-run HOST_PORT=8001"
	@echo ""

## QA: run linting only (ruff check + format check + mypy), no tests
lint: ## QA: run ruff check, ruff format --check, and mypy
	ruff check .
	ruff format --check .
	mypy --ignore-missing-imports .

## QA: run all tests (unit + browser e2e)
test: ## QA: run all tests — unit + Playwright e2e
	PYTHONPATH=. $(PYTHON) -m pytest

## QA: run unit tests only (fast, no browser)
test-unit: ## QA: run unit tests only (excludes tests/e2e/ and tests/integration/)
	PYTHONPATH=. $(PYTHON) -m pytest --ignore=tests/e2e --ignore=tests/integration

## QA: run unit tests in parallel (requires pytest-xdist: uv add --dev pytest-xdist)
test-unit-fast: ## QA: run unit tests in parallel across all CPUs
	PYTHONPATH=. $(PYTHON) -m pytest --ignore=tests/e2e --ignore=tests/integration -n auto

## QA: run Playwright browser e2e tests only
test-e2e-local: ## QA: run Playwright browser flow tests locally
	PYTHONPATH=. $(PYTHON) -m pytest tests/e2e -v

## QA: run e2e tests in parallel with 2 workers (each gets its own browser + server)
test-e2e-parallel: ## QA: run Playwright e2e tests with 2 parallel workers
	PYTHONPATH=. $(PYTHON) -m pytest tests/e2e -n 2 -v

test-e2e-stage: ## QA: run Playwright browser flow tests against stage
	E2E_BASE_URL=$(STAGE_URL) PYTHONPATH=. $(PYTHON) -m pytest tests/e2e -n 2 -v

## QA: run QATP security + practice regression tests against stage
test-qatp-stage: ## QA: QATP (XSS, practice ui_language, voice banner) vs stage
	E2E_BASE_URL=$(STAGE_URL) PYTHONPATH=. $(PYTHON) -m pytest tests/e2e/test_qatp.py -n 2 -v

## QA: progress API integration tests against stage. NOTE: stage no longer sets ALLOW_LOCAL_DEV_AUTH (issue #76, it shares prod data), so the user-stage token is rejected unless you temporarily enable it.
test-progress-stage: ## QA: progress API integration tests vs stage
	PROGRESS_TEST_BASE_URL=$(STAGE_URL) PROGRESS_TEST_TOKEN=user-stage PYTHONPATH=. $(PYTHON) -m pytest tests/integration -v

## QA: run progress API integration tests against prod (mock user, requires ALLOW_LOCAL_DEV_AUTH=true)
test-progress-prod: ## QA: progress API integration tests vs prod
	PROGRESS_TEST_BASE_URL=$(PROD_URL) PROGRESS_TEST_TOKEN=user-prod PYTHONPATH=. $(PYTHON) -m pytest tests/integration -v

## QA: run demand regression tests
test-demand: ## QA: run demand regression tests
	PYTHONPATH=. $(PYTHON) -m pytest -q tests/test_recommendation_regression.py

## LOCAL: run app without Docker
local-run: ## LOCAL: run uvicorn with reload
	set -a && . $(PWD)/.env && set +a && $(PYTHON) -m uvicorn app.main:app --reload --port $(HOST_PORT)

## LOCAL DOCKER: build image
docker-build: ## LOCAL DOCKER: build image
	docker build -t $(IMAGE_NAME) .

## LOCAL DOCKER: run local image
docker-run: ## LOCAL DOCKER: run container on HOST_PORT -> CONTAINER_PORT
	docker run --rm --name $(CONTAINER_NAME) -p $(HOST_PORT):$(CONTAINER_PORT) $(IMAGE_NAME)

## LOCAL DOCKER: stop running container
docker-stop: ## LOCAL DOCKER: stop named container
	-docker stop $(CONTAINER_NAME)

## LOCAL DOCKER: remove stopped container
docker-rm: ## LOCAL DOCKER: remove named container if present
	-docker rm -f $(CONTAINER_NAME)

## LOCAL DOCKER: rebuild and run
docker-dev: docker-rm docker-build docker-run ## LOCAL DOCKER: rebuild image and run container

## LOCAL DOCKER: print local docker URL
docker-url: ## LOCAL DOCKER: show browser URL
	@echo http://localhost:$(HOST_PORT)

## GCP: print resolved image URL
gcp-image: ## GCP: show image reference
	@echo $(GCP_IMAGE)

## GCP: ensure GCP_PROJECT is set
gcp-check: ## GCP: validate required variables
	@test -n "$(GCP_PROJECT)" || (echo "ERROR: set GCP_PROJECT, e.g. make gcp-<...> GCP_PROJECT=my-project" && exit 1)

## GCP: login to gcloud
gcp-login: gcp-check ## GCP: login with gcloud
	gcloud auth login
	gcloud config set project $(GCP_PROJECT)

## GCP: configure Docker auth for Artifact Registry
gcp-auth: gcp-check ## GCP: configure docker auth
	gcloud auth configure-docker $(GCP_REGION)-docker.pkg.dev

## GCP: show deployed prod service URL
gcp-open-prod: gcp-check ## GCP: print prod Cloud Run service URL
	gcloud run services describe $(GCP_SERVICE) \
		--region $(GCP_REGION) \
		--format='value(status.url)'

## GCP: show deployed stage service URL
gcp-open-stage: gcp-check ## GCP: print stage Cloud Run service URL
	gcloud run services describe $(GCP_STAGE_SERVICE) \
		--region $(GCP_REGION) \
		--format='value(status.url)'

## GCP: backward-compatible alias for prod URL
gcp-open: gcp-open-prod ## GCP: print Cloud Run service URL

## GCP: map stage domain to stage service
gcp-map-stage: gcp-check ## GCP: create domain mapping for stage.verbboard.com
	gcloud beta run domain-mappings create \
		--service $(GCP_STAGE_SERVICE) \
		--domain stage.verbboard.com \
		--region $(GCP_REGION)

## GCP: map prod domain to prod service
gcp-map-prod: gcp-check ## GCP: create domain mapping for verbboard.com
	gcloud beta run domain-mappings create \
		--service $(GCP_SERVICE) \
		--domain verbboard.com \
		--region $(GCP_REGION)

## GCP: list domain mappings
gcp-domain-status: gcp-check ## GCP: list domain mappings
	gcloud beta run domain-mappings list \
		--region $(GCP_REGION)

## GCP: show image currently deployed to stage
gcp-stage-image: gcp-check ## GCP: print stage image reference
	@gcloud run services describe $(GCP_STAGE_SERVICE) \
		--region $(GCP_REGION) \
		--format='value(spec.template.spec.containers[0].image)'

## GCP: apply Cloud Build trigger for stage from cloudbuild-trigger.stage.yaml
apply-trigger-stage: gcp-check ## GCP: import/update stage Cloud Build trigger (region=us-east1)
	gcloud builds triggers import \
		--source=cloudbuild-trigger.stage.yaml \
		--region=$(GCP_REGION) \
		--project=$(GCP_PROJECT)

## GCP: build current branch locally and deploy to stage (any branch, no Cloud Build trigger needed)
gcp-deploy-stage: gcp-check gcp-auth ## GCP: build + push + deploy current branch to stage
	$(eval SHA := $(shell git rev-parse HEAD))
	$(eval IMG := $(GCP_REGION)-docker.pkg.dev/$(GCP_PROJECT)/$(GCP_REPOSITORY)/$(IMAGE_NAME):$(SHA))
	@echo "Deploying $(shell git rev-parse --abbrev-ref HEAD) -> stage"
	@echo "Image: $(IMG)"
	docker build -t $(IMG) .
	docker push $(IMG)
	gcloud run deploy $(GCP_STAGE_SERVICE) \
		--image=$(IMG) \
		--region=$(GCP_REGION) \
		--platform=managed \
		--allow-unauthenticated \
		--project=$(GCP_PROJECT) \
		--set-env-vars=$(COMMON_ENV_VARS),ENVIRONMENT=stage,EDITION=plus,AUDIO_BUCKET=$(AUDIO_BUCKET_PROD),AUTOGEN_ENABLED=false,SPEECH_POC_ENABLED=true,SPEECH_PRACTICE_ENABLED=true \
		--set-secrets=$(STAGE_SECRETS)
	$(MAKE) firebase-deploy-hosting
	$(MAKE) firebase-deploy-firestore

## Firebase: deploy Hosting static files (public/) to both prod + stage sites
firestore-drift: ## Firestore: read-only check that live rules + composite indexes match firestore.rules / firestore.indexes.json (exit 1 on drift)
	PYTHONPATH=. $(PYTHON) -m tools.check_firestore_drift --project $(GCP_PROJECT)

firebase-deploy-hosting: ## Firebase: push public/ to Firebase Hosting (both verbboard.com + stage.verbboard.com)
	firebase deploy --only hosting --project $(GCP_PROJECT)

firebase-deploy-firestore: ## Firebase: deploy firestore.rules + firestore.indexes.json (shared prod/stage project; stage pipeline only, never the prod promotion)
	firebase deploy --only firestore --project $(GCP_PROJECT)

## GCP: promote currently deployed stage image to prod
gcp-promote-stage-to-prod: audit-verb-ids gcp-check validate-stage gcp-setup-prod-audio ## GCP: promote deployed stage image to prod (TAG=label, default: YYYYMMDD)
	$(eval STAGE_IMAGE := $(shell gcloud run services describe $(GCP_STAGE_SERVICE) --region $(GCP_REGION) --format='value(spec.template.spec.containers[0].image)'))
	@test -n "$(STAGE_IMAGE)" || (echo "ERROR: could not determine stage image" && exit 1)
	@test -n "$(PROD_SERVICE_URL)" || (echo "ERROR: could not read the prod service URL (persona review audience)" && exit 1)
	@echo "Persona review GitHub token: $(if $(findstring GITHUB_ISSUES_TOKEN,$(PROD_SECRETS)),attached (a GitHub issue is opened too),not attached (email and banner only))"
	@echo "Promoting stage image to prod:"
	@echo "  $(STAGE_IMAGE)"
	gcloud run deploy $(GCP_SERVICE) \
		--image $(STAGE_IMAGE) \
		--region $(GCP_REGION) \
		--platform managed \
		--set-env-vars $(COMMON_ENV_VARS),ENVIRONMENT=prod,EDITION=free,AUDIO_BUCKET=$(AUDIO_BUCKET_PROD),PERSONA_REVIEW_REPO=$(PERSONA_REVIEW_REPO),PERSONA_REVIEW_INVOKER_EMAIL=$(PERSONA_REVIEW_SA),PERSONA_REVIEW_AUDIENCE=$(PROD_SERVICE_URL) \
                --set-secrets $(PROD_SECRETS) \
		--allow-unauthenticated
	@echo "Waiting 10s for prod instance to activate (Cloud Run starts at 0 instances)..."
	sleep 10
	$(eval _PROD_LABEL := $(if $(TAG),release-$(TAG),prod-$(shell date +%Y%m%d)))
	gcloud artifacts docker tags add $(STAGE_IMAGE) \
		$(GCP_REGION)-docker.pkg.dev/$(GCP_PROJECT)/$(GCP_REPOSITORY)/$(IMAGE_NAME):$(_PROD_LABEL)
	@echo "Tagged: $(_PROD_LABEL)"
	$(MAKE) firebase-deploy-hosting

## GCP: create bucket if missing
gcp-ensure-bucket: gcp-check
	@test -n "$(BUCKET)" || (echo "ERROR: BUCKET is required" && exit 1)
	@if ! gcloud storage buckets describe gs://$(BUCKET) --format='value(name)' >/dev/null 2>&1; then \
		echo "Creating bucket gs://$(BUCKET)"; \
		gcloud storage buckets create gs://$(BUCKET) \
			--location=$(GCP_REGION) \
			--uniform-bucket-level-access; \
	else \
		echo "Bucket gs://$(BUCKET) already exists"; \
	fi

## GCP: grant runtime service account write access to bucket
gcp-grant-bucket-writer: gcp-check
	@test -n "$(BUCKET)" || (echo "ERROR: BUCKET is required" && exit 1)
	@test -n "$(SERVICE_ACCOUNT)" || (echo "ERROR: SERVICE_ACCOUNT is required" && exit 1)
	gcloud storage buckets add-iam-policy-binding gs://$(BUCKET) \
		--member="serviceAccount:$(SERVICE_ACCOUNT)" \
		--role="roles/storage.objectCreator"

## GCP: grant runtime service account read/write access to bucket
gcp-grant-bucket-audio-access: gcp-check
	@test -n "$(BUCKET)" || (echo "ERROR: BUCKET is required" && exit 1)
	@test -n "$(SERVICE_ACCOUNT)" || (echo "ERROR: SERVICE_ACCOUNT is required" && exit 1)
	gcloud storage buckets add-iam-policy-binding gs://$(BUCKET) \
		--member="serviceAccount:$(SERVICE_ACCOUNT)" \
		--role="roles/storage.objectAdmin"

## GCP: ensure prod audio bucket exists and grant access
gcp-setup-prod-audio: gcp-check
	$(MAKE) gcp-ensure-bucket BUCKET=$(AUDIO_BUCKET_PROD)
	$(MAKE) gcp-grant-bucket-audio-access BUCKET=$(AUDIO_BUCKET_PROD) SERVICE_ACCOUNT=$(GCP_RUNTIME_SERVICE_ACCOUNT)

## GCP: pre-cache audio for AUDIO_LANG (default: all) to prod bucket
cache-audio-prod: gcp-check ## GCP: cache-audio-prod [AUDIO_LANG=he]
	$(PYTHON) -m tools.cache_audio --language $(or $(AUDIO_LANG),all) \
		--project $(GCP_PROJECT) --bucket $(AUDIO_BUCKET_PROD)

## GCP: dry-run audit — show missing audio for prod bucket
audit-audio-prod: gcp-check ## GCP: audit-audio-prod [AUDIO_LANG=he]
	$(PYTHON) -m tools.cache_audio --language $(or $(AUDIO_LANG),all) \
		--project $(GCP_PROJECT) --bucket $(AUDIO_BUCKET_PROD) --dry-run

## QA: check the Anthropic API key works and has credit (one 1-token call); SOURCE=secret tests the prod/stage key
check-anthropic-credit: ## QA: check-anthropic-credit [SOURCE=secret]
	$(PYTHON) -m tools.check_anthropic_credit $(if $(filter secret,$(SOURCE)),--secret --project $(GCP_PROJECT),)

## QA: replay search demand that failed during an Anthropic outage (dry run; EXECUTE=1 generates)
replay-failed-demand: ## QA: replay-failed-demand [EXECUTE=1]
	$(PYTHON) -m tools.replay_failed_demand $(if $(EXECUTE),--apply,)

## GCP: dry-run — show unhashed (old-style) audio blobs to delete from prod
clean-audio-prod: gcp-check ## GCP: clean-audio-prod [AUDIO_LANG=he] [EXECUTE=1]
	$(PYTHON) -m tools.clean_audio --language $(or $(AUDIO_LANG),all) \
		--project $(GCP_PROJECT) --bucket $(AUDIO_BUCKET_PROD) \
		$(if $(EXECUTE),--execute,)

## GCP: grant runtime service account Firestore access
gcp-grant-firestore-access: gcp-check
	@test -n "$(SERVICE_ACCOUNT)" || (echo "ERROR: SERVICE_ACCOUNT is required" && exit 1)
	gcloud projects add-iam-policy-binding $(GCP_PROJECT) \
		--member="serviceAccount:$(SERVICE_ACCOUNT)" \
		--role="roles/datastore.user"

## GCP: ensure stage runtime has Firestore access
gcp-setup-stage-firestore: gcp-check
	$(MAKE) gcp-grant-firestore-access SERVICE_ACCOUNT=$(GCP_RUNTIME_SERVICE_ACCOUNT)

## GCP: ensure prod runtime has Firestore access
gcp-setup-prod-firestore: gcp-check
	$(MAKE) gcp-grant-firestore-access SERVICE_ACCOUNT=$(GCP_RUNTIME_SERVICE_ACCOUNT)

## GCP: redeploy stage with latest secret versions (no image rebuild -- use after Secret Manager updates)
gcp-update-secrets-stage: gcp-check ## GCP: pull latest secrets into stage without rebuilding
	gcloud run services update $(GCP_STAGE_SERVICE) \
		--region=$(GCP_REGION) \
		--project=$(GCP_PROJECT) \
		--update-secrets=$(STAGE_SECRETS)

## GCP: redeploy prod with latest secret versions (no image rebuild -- use after Secret Manager updates)
gcp-update-secrets-prod: gcp-check ## GCP: pull latest secrets into prod without rebuilding
	gcloud run services update $(GCP_SERVICE) \
		--region=$(GCP_REGION) \
		--project=$(GCP_PROJECT) \
		--update-secrets=$(PROD_SECRETS)

## GCP: grant Cloud Build deployer SA Firebase Hosting Admin (one-time setup; required for firebase deploy in CI)
gcp-grant-firebase-hosting-admin: gcp-check
	gcloud projects add-iam-policy-binding $(GCP_PROJECT) \
		--member="serviceAccount:cloudbuild-deployer@$(GCP_PROJECT).iam.gserviceaccount.com" \
		--role="roles/firebasehosting.admin"

## GCP: let the Cloud Build deployer SA deploy Firestore rules + indexes (needed by the stage build's firestore step)
gcp-grant-firestore-deploy: gcp-check
	gcloud projects add-iam-policy-binding $(GCP_PROJECT) \
		--member="serviceAccount:cloudbuild-deployer@$(GCP_PROJECT).iam.gserviceaccount.com" \
		--role="roles/firebaserules.admin"
	gcloud projects add-iam-policy-binding $(GCP_PROJECT) \
		--member="serviceAccount:cloudbuild-deployer@$(GCP_PROJECT).iam.gserviceaccount.com" \
		--role="roles/datastore.indexAdmin"

## GCP: map preview domain to prod service
gcp-map-preview: gcp-check ## GCP: create domain mapping for preview.verbboard.com -> prod service
	gcloud beta run domain-mappings create \
		--service $(GCP_SERVICE) \
		--domain $(PREVIEW_DOMAIN) \
		--region $(GCP_REGION)

## GCP: show preview domain mapping status
gcp-preview-domain-status: gcp-check ## GCP: show preview domain mapping
	gcloud beta run domain-mappings describe \
		--domain $(PREVIEW_DOMAIN) \
		--region $(GCP_REGION)

## GCP: remove preview domain mapping
gcp-unmap-preview: gcp-check ## GCP: delete preview domain mapping
	gcloud beta run domain-mappings delete \
		--domain $(PREVIEW_DOMAIN) \
		--region $(GCP_REGION)

## QA: run nav smoke tests against local server (must be running on HOST_PORT)
smoke-nav-local: ## QA: nav smoke test against http://localhost:$(HOST_PORT)
	$(PYTHON) scripts/smoke_nav.py "http://localhost:$(HOST_PORT)"

## QA: run nav smoke tests against stage
smoke-nav-stage: ## QA: nav smoke test against stage.verbboard.com
	$(PYTHON) scripts/smoke_nav.py $(STAGE_URL)

validate-stage: smoke-stage smoke-nav-stage test-e2e-stage test-qatp-stage ## QA: full stage validation (smoke + nav + Playwright + QATP)

## GCP: smoke test prod
smoke-prod: gcp-check ## GCP: smoke test prod service
	@BASE_URL=${PROD_URL}; \
	test -n "$$BASE_URL" || (echo "ERROR: could not resolve prod service URL" && exit 1); \
	$(PYTHON) scripts/smoke.py "$$BASE_URL"

## GCP: smoke test stage
smoke-stage: gcp-check ## GCP: smoke test stage service
	@BASE_URL="${STAGE_URL}"; \
	test -n "$$BASE_URL" || (echo "ERROR: could not resolve stage service URL" && exit 1); \
	$(PYTHON) scripts/smoke.py "$$BASE_URL"

smoke-preview: smoke-prod ## alias (preview == prod)

## QA: audit examples for all languages
audit-examples: ## QA: read-only Firestore example audit, all languages (see tools/audit_examples.py; add ARGS="--strict --report out.csv")
	$(PYTHON) -m tools.audit_examples $(ARGS)

retention: ## Read-only signed-in retention cohorts (day 1/7/30), see tools/retention_cohort.py; add ARGS="--since 2026-10-01 --json"
	$(PYTHON) -m tools.retention_cohort $(ARGS)

persona-review-dry-run: ## Print the 3-weekly persona review issue body without opening an issue (issue #142, read-only)
	$(PYTHON) -m tools.persona_review_dry_run

persona-publish: ## Publish the current docs/marketing/personas.md as a snapshot for /admin/personas (writes live Firestore; ARGS= passes through)
	$(PYTHON) -m tools.persona_publish $(ARGS)

## GCP (owner runs, issue #142): service account, weekly Cloud Scheduler job and an email alert for a due review.
##   make gcp-setup-persona-review ALERT_EMAIL=you@example.com
## then `make gcp-promote-stage-to-prod` (adds the env vars the route needs), then run the job once:
##   gcloud scheduler jobs run $(PERSONA_REVIEW_JOB) --location $(GCP_REGION)   (the first review is due at once)
gcp-setup-persona-review: gcp-check ## GCP: create persona-review service account, weekly Scheduler job and email alert (owner runs; needs ALERT_EMAIL=)
	@test -n "$(PROD_SERVICE_URL)" || (echo "ERROR: could not read the prod service URL" && exit 1)
	@test -n "$(ALERT_EMAIL)" || (echo "ERROR: pass ALERT_EMAIL=you@example.com" && exit 1)
	gcloud iam service-accounts describe $(PERSONA_REVIEW_SA) --project $(GCP_PROJECT) >/dev/null 2>&1 || \
		gcloud iam service-accounts create $(PERSONA_REVIEW_SA_NAME) --project $(GCP_PROJECT) --display-name "VerbBoard persona review trigger"
	@if gcloud secrets describe $(PERSONA_REVIEW_SECRET) --project $(GCP_PROJECT) >/dev/null 2>&1; then \
		gcloud secrets add-iam-policy-binding $(PERSONA_REVIEW_SECRET) --project $(GCP_PROJECT) \
			--member serviceAccount:$(GCP_RUNTIME_SERVICE_ACCOUNT) --role roles/secretmanager.secretAccessor; \
	else echo "Secret $(PERSONA_REVIEW_SECRET) not found: skipping the optional GitHub issue grant"; fi
	gcloud scheduler jobs describe $(PERSONA_REVIEW_JOB) --location $(GCP_REGION) --project $(GCP_PROJECT) >/dev/null 2>&1 && \
		gcloud scheduler jobs update http $(PERSONA_REVIEW_JOB) --location $(GCP_REGION) --project $(GCP_PROJECT) \
			--schedule "$(PERSONA_REVIEW_SCHEDULE)" --time-zone UTC --uri "$(PROD_SERVICE_URL)/internal/persona-review" --http-method POST \
			--oidc-service-account-email $(PERSONA_REVIEW_SA) --oidc-token-audience "$(PROD_SERVICE_URL)" || \
		gcloud scheduler jobs create http $(PERSONA_REVIEW_JOB) --location $(GCP_REGION) --project $(GCP_PROJECT) \
			--schedule "$(PERSONA_REVIEW_SCHEDULE)" --time-zone UTC --uri "$(PROD_SERVICE_URL)/internal/persona-review" --http-method POST \
			--oidc-service-account-email $(PERSONA_REVIEW_SA) --oidc-token-audience "$(PROD_SERVICE_URL)"
	@set -e; \
	CH=$$(gcloud beta monitoring channels list --project $(GCP_PROJECT) --format='value(name,labels.email_address)' | awk -F'\t' -v e="$(ALERT_EMAIL)" '$$2==e {print $$1; exit}'); \
	if [ -z "$$CH" ]; then CH=$$(gcloud beta monitoring channels create --project $(GCP_PROJECT) --type=email --display-name "VerbBoard owner email" --channel-labels=email_address=$(ALERT_EMAIL) --format='value(name)'); fi; \
	test -n "$$CH" || (echo "ERROR: no email notification channel" && exit 1); \
	EXISTING=$$(gcloud alpha monitoring policies list --project $(GCP_PROJECT) --filter="displayName=$(PERSONA_REVIEW_ALERT_NAME)" --format='value(name)'); \
	if [ -n "$$EXISTING" ]; then echo "Alert policy $(PERSONA_REVIEW_ALERT_NAME) already exists (delete it first to change it)"; \
	else sed "s|__CHANNEL__|$$CH|" tools/persona_review_alert_policy.json | gcloud alpha monitoring policies create --project $(GCP_PROJECT) --policy-from-file=/dev/stdin; fi
	@echo "Done. Promote prod, then run the job once to open the first review and test the email."

## QA: audit English examples
audit-en: ## QA: run example audit for English
	$(PYTHON) -m tools.audit_examples --language en $(ARGS)

## QA: audit Russian examples
audit-ru: ## QA: run example audit for Russian
	$(PYTHON) -m tools.audit_examples --language ru $(ARGS)

## QA: audit Hebrew examples
audit-he: ## QA: run example audit for Hebrew
	$(PYTHON) -m tools.audit_examples --language he $(ARGS)

## QA: audit Spanish examples
audit-es: ## QA: run example audit for Spanish
	$(PYTHON) -m tools.audit_examples --language es $(ARGS)

## QA: audit generated verb ID collisions
audit-verb-ids: ## QA: audit generated verb ID collisions
	PYTHONPATH=. ${PYTHON} tools/audit_verb_id_collisions.py
