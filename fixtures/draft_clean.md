# Decision Delta: Okta MCP Server Prompt Injection

**Verdict: Act — patch now.**

## WHAT CHANGED

Okta published CVE-2026-135413 on 2026-12-15. Before 1.1.9, okta-mcp-server passes System Log fields to the connected model "without demarcated content boundaries" [1]. Affected versions are "from 0 before 1.1.9"; 1.1.9 is unaffected [1]. Base score: 5.9 (Medium) [1].

## THE DECISION THIS TOUCHES

Your identity assistant is an untrusted input channel. An unauthenticated attacker can write to the fields it reads. This is an access-control and procurement question, not a patching question.

## RECOMMENDED ACTION

1. Upgrade okta-mcp-server to 1.1.9 or later.
2. Give log-reading assistants read-only scopes; keep a separate approved path for changes.
3. Require explicit confirmation for every state-modifying tool call.

## WHAT WE COULDN'T VERIFY

Whether any tenant has been exploited. The advisory reports no exploitation.
