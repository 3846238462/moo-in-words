<!-- SPDX-License-Identifier: MIT -->
# Licensing

| Folder | Licence | Why |
| --- | --- | --- |
| dosbox/ (patch, hook header, configuration) | GPL-2.0-or-later | The hook is compiled into DOSBox, which is GPL-2.0-or-later, so it takes the same licence. |
| frontend/ (Python front end, launcher, wrapper) | MIT | Separate programs of our own. |
| tests/ | MIT | Separate programs of our own. |
| top-level documents and .gitignore | MIT | Our own writing. The licence text is frontend/LICENSE (MIT). |

Each folder with code has its own LICENSE file, and every file starts with an SPDX line naming its
licence. The exceptions are the LICENSE texts themselves and SHA256SUMS, a generated list of checksums.

## The boundary between the two parts

The front end and the hooked DOSBox are separate programs that only exchange plain files:

- the front end appends text commands (such as "ANS" and a field number) to a command file that the hook reads;
- the hook writes a text log and a raw memory export file that the front end reads;
- the copy-check answer goes through a one-line file that the hook reads once and deletes.

Neither part links to, loads or includes the other, and no code is shared between them. The launcher
(frontend/moorun.py) starts DOSBox as an ordinary separate process.

## No binaries

Only source and a patch are provided. To use the hook you build DOSBox 0.74-3 yourself from its
official source release (see BUILD-AND-RUN.md). If you pass on a binary you build, the GPL's terms
for DOSBox apply to it, including offering the corresponding source.
