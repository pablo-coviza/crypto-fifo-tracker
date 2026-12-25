# Security policy

## Reporting a vulnerability

Please use GitHub private vulnerability reporting: open the **Security** tab of this repository and click **Report a vulnerability**. Do not open a public issue.

You can expect a first answer within 7 days. This is a one-person project, so fixes are best effort.

## What matters most here

The tracker only reads. Two things would be serious and are worth a report:

- anything that could make it send a request that changes an account or moves funds;
- anything that could leak a Kraken API key, a wallet address or a balance (into logs, into the generated files of someone else, into a public repository).

## Using it safely

- Give the Kraken API key only the two query permissions listed in the README. A key that can trade or withdraw is never needed.
- Keep the key in environment variables or repository secrets, never in `config.json` or in the code.
- `config.json`, `data/` and `output/` hold your addresses and balances. They are ignored by git on purpose: commit them only to a private repository.

## Supported versions

No version has been released yet. Fixes go to the `main` branch.
