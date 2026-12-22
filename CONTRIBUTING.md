# Contributing to Folio

[中文](CONTRIBUTING_CN.md) · [Developer handbook](docs-for-dev/README.md) · [Project guidelines](AGENTS.md)

Start with the [source setup](docs-for-dev/AGENT_SETUP.md) and [study workflow](docs-for-dev/STUDY_AGENT.md). Use a branch based on `main`. Keep existing study data and account settings intact.

## Report a problem

Open a [Folio issue](https://github.com/5h3rd1l/Folio/issues) with the steps to reproduce, expected result, observed behavior, operating system and commit. Use synthetic courses and remove names, keys, account details and private materials from screenshots and logs. Report security concerns privately to the repository owner.

## Submit a change

1. Describe the learner problem, affected flow and any changes to storage, provider costs or permissions.
2. Follow the [development guide](docs-for-dev/DEVELOPMENT.md) and run the [checks](docs-for-dev/TESTING.md) for the affected components. Include the commands and outcomes. Identify any integration you could only simulate.
3. Update the relevant guide and include a sanitized screenshot for visible changes. Preserve license notices and source credits.
4. Open a pull request against `main`. Explain how to verify the change and how existing users can recover if a migration fails.
