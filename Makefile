.DEFAULT_GOAL := mac-help

.PHONY: mac-help mac-doctor mac-preview mac-install mac-status mac-logs mac-restart
mac-help: ## Mac service commands
	@echo "Phoresis · docs/INSTALL-MAC.md"
	@awk -F ':.*## ' '/^mac-[a-z]+:.*## / && $$1 != "mac-help" {printf "  make %-14s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

mac-doctor: ## Check prerequisites without making changes
	@scripts/mac/phoresis.sh doctor

mac-preview: ## Preview installation without starting services
	@scripts/mac/phoresis.sh install --dry-run $(ARGS)

mac-install: ## Install the permanent Mac service
	@scripts/mac/phoresis.sh install $(ARGS)

mac-status: ## Check the installed services
	@scripts/mac/phoresis.sh status

mac-logs: ## Follow the service log, Ctrl+C to exit
	@scripts/mac/phoresis.sh logs web

mac-restart: ## Restart the installed service with a brief interruption
	@scripts/mac/phoresis.sh restart
