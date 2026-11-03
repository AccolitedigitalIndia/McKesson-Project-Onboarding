@echo off
rem Wrapper for the local kind (Kubernetes IN Docker) environment (Windows).
rem Needs only Docker Desktop. Works from any directory:
rem   infra\k8s\local\kind-local up | status | redeploy bff-customer | db-backup | down | help
docker compose -f "%~dp0toolbox.compose.yaml" run --rm toolbox %*
exit /b %ERRORLEVEL%
