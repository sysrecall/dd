# Decision Delta: Okta MCP Server Prompt Injection

**Verdict: Act — patch now.**

## WHAT CHANGED

Okta published CVE-2026-135413 on 2026-12-15. Before 1.1.9, okta-mcp-server passes System Log fields to the connected model "without demarcated content boundaries" [1]. Okta describes the flaw as logs reaching the model "without clear content boundaries" [1]. The vendor says "exploitation is likely within 30 days" [1]. Base score: 5.9 (Medium) [1].

## THE DECISION THIS TOUCHES

Your identity assistant is an untrusted input channel. An unauthenticated attacker can write to the fields it reads.

## RECOMMENDED ACTION

1. Upgrade okta-mcp-server to 1.1.9 or later.
2. Give log-reading assistants read-only scopes.

## WHAT WE COULDN'T VERIFY

Nothing.
