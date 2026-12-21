# Decision Delta: Unpatched iOS Sandbox Escape Forces a Fleet Decision

## WHAT CHANGED
A researcher has published hotd0g, a sandbox escape for iOS 15.0 to 27.3 (RC), calling it "a 0 day" as of writing and saying the notice will be updated once it is "finally fixed" [2]. The release says it can "read and write" /private/var/mobile/Containers, /private/var/mobile/Media and /private/var/mobile/Library and anything mobile owned under them, "excluding Keychain, TCC and live Health"; it "runs as mobile", has sandbox exceptions, and exposes an XPC interface. The title attributes publication to "no response from Apple" [2].

This lands alongside vendor and legal shifts that affect incident response, not just endpoint security. A critique argues Anthropic’s API is too expensive to serve as a platform [1]. A postdoc reports that Opus 5.5 refuses "machine learning for biology" work after "the safeguards flagged my session" [3]. A new license excludes Anthropic, PBC "from any rights whatsoever" while reserving "text-and-data-mining rights" [5]. In Canada, the House of Commons passed Bill C-22; as described, it retains "an open-ended right to issue permanently secret orders" and lets government require "electronic service providers in Canada" to "record the movements and activities of their users", while accepting an amendment making it easier for providers to attempt to refuse "orders that would compromise the security of their services" [4].

## THE DECISION THIS TOUCHES
Whether to restrict or apply compensating controls to corporate and BYOD iPhone access on iOS 15.0 to 27.3 (RC) while the reported sandbox escape remains unpatched.

Delay leaves affected devices with a potential path to container, media, and Library data. Until Apple patches or a validated mitigation exists, every iPhone in the affected range that can reach corporate mail, SSO, VPN, customer data, or source code is in scope [2]. For BYOD, the exclusion of Keychain, TCC and live Health does not protect the data that remains reachable. If Canadian service-provider obligations apply, device data handling and incident response also become legal exposure [4]. And if security or remediation work depends on a single model provider, pricing, safety refusals, or licensing can disrupt response when a patch or investigation is time-sensitive [1][3][5].

## RECOMMENDED ACTION
- Approve an interim mobile-access policy now. Inventory managed and BYOD iPhones in the affected range and classify which can reach corporate mail, SSO, VPN, customer data, or code repositories.
- Block or suspend corporate access for affected devices that cannot be upgraded or replaced. If business need requires continued access, require a managed device, limit locally stored corporate data in container-backed apps and media, and record the accepted risk with an owner. Do not treat exclusions for Keychain, TCC, or live Health as sufficient protection for the rest.
- Ask Apple and your mobile-management vendor for patch status, mitigations, and timelines. Do not run the publicly released proof of concept on production devices.
- If Canadian service-provider obligations may apply, have legal and privacy counsel map Bill C-22’s recording and order exposure onto device data and incident-response procedures [4].
- Confirm an alternate approved model or tool path for security and remediation work so pricing, safety refusals, or licensing changes cannot block incident response [1][3][5].

## WHAT WE COULDN'T VERIFY
- The snapshot does not establish whether the sandbox escape has been exploited, how many devices are affected, what access or user interaction is required to trigger it, or whether Apple has acknowledged, patched, or mitigated it. The technical claims come from the public release and have not been independently validated [2].
- We cannot verify whether the organization has iPhones in the affected range, how BYOD access is configured, or whether Canadian service-provider obligations apply. The Bill C-22 account is from a press release, not final legislative text; the Senate’s next step and effective obligations are unconfirmed [4].
- Claude API pricing is an opinion claim with truncated supporting evidence, not a complete cost study [1]. The Opus 5.5 refusal is a single user report with no Anthropic statement or confirmed scope [3]. MITNC-1.0’s enforceability and adoption are unverified [5].
- None of these accounts proves the iOS flaw is being actively exploited or that the adjacent vendor and legal developments affect this organization.
