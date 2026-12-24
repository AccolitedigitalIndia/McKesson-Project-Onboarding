# 20-edge settings: Azure Front Door for every non-prod environment. On, with the two sandbox sites below.
# Standard is the PoC's SKU. Custom host names need the IT team (DNS); sites without one do not.

resource_group_name = "rg-mckesson-onboarding-edge-nonprod"

log_analytics = {
  workspace_name      = "law-mckesson-onboarding-nonprod"
  resource_group_name = "rg-mckesson-onboarding-data-nonprod"
}

front_door = {
  enabled = true

  # Standard: public origins, WAF custom rules only. Premium: Private Link origins and Microsoft's managed WAF rule
  # sets, at a much higher fixed monthly price. The PoC decides.
  sku_name = "Standard_AzureFrontDoor"

  # Detection logs what the WAF would block. Read the logs, then switch to Prevention.
  waf_mode = "Detection"

  # WAF custom rule: more than this many requests a minute from one client IP is blocked (only logged while
  # waf_mode is Detection). The app loads with a few dozen requests, so 1000 leaves room for normal use and tests;
  # check the WAF logs before Prevention and lower it if real traffic allows.
  rate_limit_per_minute = 1000

  # One site per public address. Two ways to define one:
  #
  # A) With a custom domain (the IT team creates the DNS records: a TXT and a CNAME per host name). Flat names, the
  #    environment last, dev keeps its current names:
  #      internal  mck.dev-bounteous.com            mck-sandbox.dev-bounteous.com            mck-qa.dev-bounteous.com
  #      customer  mck-customer.dev-bounteous.com   mck-customer-sandbox.dev-bounteous.com   mck-customer-qa.dev-bounteous.com
  #
  # B) Without one (hostname = null): served on Front Door's own name (<endpoint>-<hash>.z01.azurefd.net) with
  #    Microsoft's certificate. No DNS records, no IT. origin_host_header is then the name the ingress's
  #    certificate is for, e.g. the Azure name of the ingress IP (terraform output ingress_fqdn, sandbox 40-platform).
  #
  # Both need origin_host_name = the ingress IP (terraform output ingress_ip, sandbox 40-platform), so
  # 30-network, 40-platform and 50-cluster must be applied first. Example for the sandbox PoC, no DNS needed:
  #
  # sites = {
  #   sandbox-internal = {
  #     hostname           = null
  #     origin_host_name   = "<ingress_ip>"
  #     origin_host_header = "<ingress_fqdn>"
  #   }
  #   sandbox-customer = {
  #     hostname           = null
  #     origin_host_name   = "<ingress_ip>"
  #     origin_host_header = "<ingress_fqdn>"
  #   }
  # }
  #
  # Sandbox, with the agreed host names. Host header = host name, so the ingress tells the two apps apart by name
  # and needs a certificate for both names. origin_host_name is the sandbox ingress IP (terraform output
  # ingress_ip, sandbox 40-platform). dev and QA sites are added here later. Each site is also reachable on its
  # endpoint's azurefd.net name (output endpoint_urls) before the DNS records exist.
  sites = {
    mck-sandbox = {
      hostname         = "mck-sandbox.dev-bounteous.com"
      origin_host_name = "40.80.80.200"
    }
    mck-customer-sandbox = {
      hostname         = "mck-customer-sandbox.dev-bounteous.com"
      origin_host_name = "40.80.80.200"
    }
  }
}
