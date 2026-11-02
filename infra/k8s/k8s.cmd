@echo off
rem Wrapper for the local Kubernetes toolbox (Windows). Needs only Docker Desktop.
rem Works from any directory:
rem   infra\k8s\k8s up | status | redeploy bff-customer | db-backup | down | help
docker compose -f "%~dp0compose.yaml" run --rm k8s %*
exit /b %ERRORLEVEL%
