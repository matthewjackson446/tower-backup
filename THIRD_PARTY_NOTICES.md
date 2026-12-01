# Third-party components

Tower Backup invokes the unmodified Duplicacy CLI as a separate process. The
Docker build downloads version 3.2.5 from upstream and checks its SHA-256. The
source package does not include that binary.

Duplicacy is copyright Acrosync LLC and has its own license, reproduced in
`licenses/duplicacy-LICENSE.md`. Personal use is free; non-trial commercial
backup use requires the applicable Duplicacy license. Tower Backup's MIT
license does not remove that requirement. This is an independent project,
not an official Duplicacy product.

- Upstream: https://github.com/gilbertchen/duplicacy
- Pinned release: https://github.com/gilbertchen/duplicacy/releases/tag/v3.2.5
- Licensing: https://duplicacy.com/buy.html

The container uses the official Python Alpine image and Alpine tzdata.
Their licenses continue to apply. The runtime image is pinned by digest;
Alpine packages use the image's configured repositories.
