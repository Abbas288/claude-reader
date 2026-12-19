# Code signing policy

Claude Reader 1.9.0 is unsigned. The project has a manual signing workflow. A SignPath Foundation certificate has not been granted to the project. Verify individual downloads on the [Releases page](https://github.com/Abbas288/claude-reader/releases).

[Abbas288](https://github.com/Abbas288) maintains the project, reviews contributions and approves releases. The signing job requires a reviewed build of `main`. It can submit only the outer Windows installer. It cannot publish a release or change the repository.

## What a signature means

Authenticode lets Windows identify the certificate publisher and check the integrity of the signed file. [Microsoft SmartScreen](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation) can still warn about a new download. Self-signed certificates do not establish trust on other computers. A SHA-256 checksum alone does not identify a publisher.

The [SignPath Foundation](https://signpath.org/terms) offers free signing to approved open-source projects. The certificate identifies SignPath Foundation as publisher. Git commits and releases remain attributed to the project maintainer. The workflow does not sign the embedded applications, uninstaller or third-party downloads.

[Microsoft Store distribution](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/code-signing-options) is a separate option. Microsoft signs accepted MSIX packages. Publishing the current EXE via the Store would still require publisher signing.

## First-time setup for maintainers

1. Review the [eligibility and security requirements](https://signpath.org/terms), enable MFA for the project team and [apply to the Foundation](https://signpath.org/apply). Provide the repository, release and privacy links. Approval depends on the Foundation's review.
2. After approval, connect only this repository to the [SignPath GitHub integration](https://docs.signpath.io/trusted-build-systems/github). Restrict the release policy to this repository, the Windows installer workflow and the main branch. Require manual approval for each request. Use [the installer configuration](installer/signpath.xml) as the default artifact configuration. It checks the ZIP member name, product and build version.
3. In GitHub, create an environment named `signing`. Restrict it to `main`. Add the submitter token as the environment secret `SIGNPATH_API_TOKEN`. Use a submitter account without approval rights. Keep credentials out of commits, issues and build logs.
4. Set the environment variables below in GitHub, using the values assigned to the project.

| Variable | Value |
| --- | --- |
| `SIGNPATH_ORGANIZATION_ID` | SignPath organization ID |
| `SIGNPATH_PROJECT_SLUG` | Project slug |
| `SIGNPATH_POLICY_SLUG` | Signing policy slug |
| `SIGNPATH_PUBLISHER` | Exact simple name on the approved signing certificate |

## Release procedure

1. Under **Actions → Windows installer → Run workflow**, select `main`. Leave signing off for a test build. This mode needs no signing credentials.
2. For an approved release, enable the signing request. Review the commit, test results and build origin in SignPath before approving. The job waits up to one hour.
3. Download **signed-installer**. The workflow checks the product, version, embedded Authenticode signature, publisher and timestamp before computing `SHA256SUMS.txt`. A failed check blocks this artifact.
4. Test the installer on a clean Windows profile. Publish the verified EXE and its matching checksum together in a new GitHub release. Link this policy and the privacy information from the release. Once the service is approved and used, include the Foundation's required credit on the project and release pages.

## Privacy

The [player guide](GUIDE.md#privacy-and-voices) describes local selections, temporary audio, Claude responses and optional cloud processing. Setup retrieves [pinned components](installer/components.txt) from their publishers. Desktop selections and pasted text use local speech. The optional Claude Code integration can send a failed voice clip's text and remaining text to Microsoft for speech synthesis. The browser extension requires separate opt-in for this fallback. See the [Microsoft privacy statement](https://www.microsoft.com/privacy/privacystatement) and [GitHub privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement).

Only the installer build and its build provenance are submitted for signing. The workflow uses GitHub-hosted runners and has no access to an installed user's text or audio.
