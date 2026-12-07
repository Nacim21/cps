# Original saved experiment results (kept intact)

The original ZIP had two run folders. The principal experiment run was:
`results/20261205T190723Z-4aa921/`.

## Historical files under that run

| Historical folder | Maps to organized experiment | Finding |
|---|---|---|
| `active/` | 01 Endpoint discovery | 9/9 reachable services |
| `fingerprint/` | 02 Protocol fingerprint | 9 identities unknown |
| `identification/` | 03 Device classification | 5 controller-like, 4 field-like candidates |
| `functional/` | 04 Register interfaces | 5 broad, 2 holding+input, 2 input-only |
| `relationships/` | Superseded pilot, archived evidence only | 45 rounds, 11 changed channels, no repeated associations |
| `repeated/rr-20261205T205741-0cbb8b/` | 05 Functional relationships | 112 rounds; 18 candidate register pairs; 3 distinct endpoint pairs |
| `private/` | **Examiner-only reference** | Truth, condition schedule and postscan evaluation |

The separate examiner found the 18 candidate pairs aligned with the six
reservoir set/restore events, but **not** evidence of direct communication.
Exact PLC roles remain unknown from the read-only observer's interface.

The original results were not renamed or rewritten because that would break
checksums, private evaluation references, or historical reproducibility.
New experiment runs use numbered result folder names.

Open the principal saved output (run this in your Mac terminal from the
`blackbox_research` folder):

```bash
BB_RUN_DIR=$(cat results/LATEST.txt)
open "$BB_RUN_DIR/report.html"
```

Or use Finder to browse `results/20261205T190723Z-4aa921/`.

**Do not publish** the `results/private/` data or mount it in the observer.
