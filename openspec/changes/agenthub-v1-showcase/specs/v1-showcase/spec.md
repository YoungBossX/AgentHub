## ADDED Requirements

### Requirement: Inspectable project overview
The V1 documentation SHALL provide a reproducible path from a user request to execution evidence, with evaluation cohorts and limits identified.

#### Scenario: A reader opens the project
- **WHEN** a reader uses the README or the public HTML page
- **THEN** they can locate setup instructions, an architecture diagram and the dated example without starting a model

#### Scenario: A reviewer checks reported scores
- **WHEN** a reviewer compares benchmark versions
- **THEN** the report distinguishes tasks, attempts, paired runs, scripted controls and ungraded failures, and links to the original receipts

#### Scenario: Public project walkthrough
- **WHEN** a visitor opens the website without an account
- **THEN** both desktop and narrow layouts offer accessible navigation through actual screenshots and clearly labeled historical results

### Requirement: Limited Pages deployment
The project SHALL deploy its public homepage from V1 without writing to main or dev.

#### Scenario: The homepage changes on V1
- **WHEN** the publishing workflow runs
- **THEN** the uploaded site contains only index.html and the explicitly selected images
- **AND** documentation links point to the GitHub repository, with no dependency on a local walkthrough
