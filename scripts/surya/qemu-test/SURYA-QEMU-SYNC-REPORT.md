# Surya-on-QEMU synchronisation report

Question asked: *"Buatkan qemu seperti devices surya dan uji itu apakah
sudah sinkron"* — make the QEMU test as surya-like as possible and check
whether it is in sync.

## Hard constraint first

QEMU has **no SM7150 machine model**. The closest emulation possible is:
boot with QEMU's generic `virt` machine (GICv3, PL011, PSCI-over-HVC,
architectural timer PPIs, DRAM at `0x40000000`) but feed it the **real
surya DTB**, patched only where virt physically differs. Each patch is a
documented divergence between the surya DTB and the virt platform — the
patch list below *is* the sync result. Anything not in the patch list is
the unmodified surya DTB, and the kernel booting with it means those
parts are at least structurally consistent on an ARMv8 machine.

This is still **not** a hardware boot test: no Qualcomm MMIO, clocks,
interconnects, PMIC rails or firmware exist in QEMU. See "Not proven".

## Test matrix (logs in `logs/` of this directory)

Kernel: `Image` from the committed AnyKernel zip (`6.1.193-surya+`).
Initramfs: tiny static init (`SURYA-QEMU-TEST` marker, then power off).

| test | DTB | machine opts | result |
|---|---|---|---|
| 1 (earlier) | QEMU-generated virt | virt, a57, smp2 | reaches `/init`, power down, exit 0 |
| 2 (earlier) | pure surya | virt, a57, smp2 | hang, 0 bytes serial (60 s) |
| A | surya + platform patches | virt,gic3, a57, smp8 | reaches `/init`; CPU0 only; qcom drivers probe fake MMIO and fail gracefully (`qcom-llcc`, `qcom_aoss_qmp`: "invalid resource", PDC "unable to map…", "Bad part number" ×12); **no panic** |
| B | A + qcom `/soc` nodes `status="disabled"` (41 nodes) | same | reaches `/init`; CPU0 only; no qcom probe noise |
| C | A + CPU `reg` MPIDRs rewritten to 0..7 | same | reaches `/init`; **all 8 CPUs booted via PSCI** (`Brought up 1 node, 8 CPUs`) |
| D2 | QEMU-generated virt (runtime) | virt,gic3, a57, smp8 | reaches `/init`, 8 CPUs — QEMU baseline healthy |
| D1 | virt DTB captured via `dumpdtb` file | same | hang, 0 bytes — the `dumpdtb` file is **not identical** to the DTB QEMU generates at runtime (observed). We only *copy values* out of it into the hybrid; the hybrid boots are the validation |

Key log lines (hybrid C): `Machine model: Xiaomi Poco X3 NFC (surya)`,
`psci: PSCIv1.1 detected in firmware`, `GICv3: 256 SPIs implemented`,
`arch_timer: cp15 timer(s) running at 62.50MHz (virt)`,
`9000000.pl011: ttyAMA0 … is a PL011 rev1`,
`CPU1..CPU7: Booted secondary processor`, `Run /init as init process`,
marker, `reboot: Power down`.

## The patches (the divergence list)

Applied by `make_hybrid_dtb.py`, in order. "Hardware" column = what real
surya/SM7150 uses instead.

1. **GIC**: virt's `intc@8000000` (arm,gic-v3, GICD `0x8000000`, GICR
   `0x80a0000`, ITS child) moved to the surya root, keeping the surya
   phandle (`1`) so every `interrupt-parent` still resolves; old
   `/soc/interrupt-controller@17a00000` removed (two GICv3 nodes must not
   coexist; also `reg` cell encoding differs between `/soc` (2,2) and
   root virt nodes, so an in-place prop swap would corrupt decoding).
   Hardware: `/soc/interrupt-controller@17a00000`, GICD `0x17a00000`,
   GICR `0x17a60000`.
2. **PSCI**: virt's `psci` node copied (`method = "hvc"`, QEMU serves
   PSCI over HVC). Hardware: Qualcomm EL3/TZ over SMC — the surya DTS
   now has its own node with `method = "smc"` (see Fixes; it was missing).
3. **Timer**: `/timer` interrupts replaced with virt's encoding
   (PPI 13,14,11,10). Hardware/upstream Qualcomm pattern is PPI
   1,2,3,0 (identical in mainline `sm8150.dtsi`/`sdm845.dtsi` and in our
   `sm7150.dtsi`) — QEMU virt simply wires different PPIs. Not a DTS bug.
4. **Memory**: `reg` replaced with virt DRAM (`0x40000000` + 2G).
   Hardware: surya `/memory reg = <0 0 0 0>` — empty on purpose, the
   bootloader (ABL) fills the real map for the appended DTB.
5. **Console**: virt `pl011@9000000` node added (+ its fixed clock),
   `aliases/serial0` repointed to it; boot appends
   `console=ttyAMA0 earlycon=pl011,0x9000000`. Hardware: GENI UART
   `serial@a88000` (SE8) as `serial0`.
6. **Variant C only — CPU `reg`**: surya encodes MPIDRs `0x0, 0x100, …,
   0x700` (affinity-1 per core). QEMU virt assigns flat MPIDRs `0..7`,
   so PSCI `CPU_ON(0x100…)` returns `INVALID_PARAMETERS` → kernel
   `failed to boot CPU1..7 (-22)` in variants A/B. Rewriting `reg` to
   `0..7` (variant C) makes all 8 CPUs come up. Hardware encoding stays
   as in the DTS (Qualcomm EL3 maps those MPIDRs).
7. **Variant B only**: `status="disabled"` on all qcom-compatible nodes
   under `/soc`, so no Qualcomm driver touches MMIO that does not exist
   on virt. A vs B log diff is only the failed qcom probes above —
   proving those probes fail *gracefully* (no external abort/panic).

## DTS sync audit (`audit_sync.py`, output `logs/sync-audit.md`)

Static audit of `sm7150.dtsi` + board DTS + `pm6150.dtsi` (95 nodes,
54 compatibles) against `drivers/` sources and `surya_defconfig`.
Structural errors found **before** the fixes below: 4. After: **0**.

### Fixed in `arch/arm64/boot/dts/qcom/sm7150.dtsi`

1. **Missing `/psci` node** (audit ERROR). All 8 CPUs declare
   `enable-method = "psci"` but no psci node existed — the kernel's
   `psci_init` would fail and secondary CPUs could not be brought up
   on hardware. Added `compatible = "arm,psci-1.0"`, `method = "smc"`
   (pattern copied from upstream `sm8150.dtsi`, minus its power-domain
   subnodes which our CPUs do not reference).
2. **`reg` cell-format bugs** (audit ERROR ×3). `intc`
   (`interrupt-controller@17a00000`), `pdc` (`interrupt-controller@b220000`)
   and `rsc` (`rsc@18200000`, rpmh-rsc) used 2-word `reg` groups under a
   `#address-cells=<2> #size-cells=<2>` `/soc` bus. The kernel decodes
   `reg` as (addr,size) cell tuples of the *parent bus*, so e.g. the
   GIC's two ranges would have been decoded as one bogus range
   (addr `0x17a00000_0x00010000`, size `0x17a60000_0x00100000`) — the GIC
   would never probe on hardware. Fixed to 4-word groups matching
   upstream `sm8150.dtsi` form. (Other nodes — gcc, reserved-memory,
   spmi pmics — already used the correct width; the audit now checks
   every node's groups against its parent bus.)
3. **Empty `/psi` junk node removed** (compatible `qcom,psi`, no reg, no
   driver in tree, no phandle references).
4. **APSS watchdog disabled** (`watchdog@17c10000` → `status="disabled"`
   with comment). `qcom,apss-wdt-sm8150` has no driver in this tree
   (`drivers/watchdog/qcom-wdt.c` carries only kpss/scss compatibles);
   an enabled node would falsely claim a working watchdog/restart.

### Remaining known gaps (audit table, not structural errors)

- `qcom,sm6150-aggre2_noc`, `qcom,sm6150-compute_noc`: no driver strings
  in this tree (`drivers/interconnect/qcom/sm6150.c` covers aggre1 and
  the virt/graph types only). Nodes kept (other nodes reference them);
  interconnect paths through them will not function until drivers land.
- `qcom,sm8150-osm-l3`: driver exists but `CONFIG_INTERCONNECT_QCOM_OSM_L3`
  is off because `osm-l3.h (sm8150)` is missing from this tree
  (build fix from the porting session; re-enable with the header).
- `/memory reg = <0 0 0 0>`: intentional (ABL fills it), flagged as WARN.
  Raw boot without bootloader patching would see no RAM.
- Timer PPI pattern 1,2,3,0 with flags `0xf08`: matches upstream
  Qualcomm practice; only a divergence vs QEMU virt (patch #3 above).
- UFS stays `status="disabled"` in the DTS (previous session decision,
  fallback compatible `qcom,sm8150-ufshc` not yet hardware-validated).

Audit verdict counts after fixes: OK=40, ARCH=17 (cpu/cache, handled by
arch code), DISABLED-IN-DTS=4 (ufshc, ufs-phy, watchdog, adc-tm),
DRIVER-DISABLED=1 (osm-l3), NO-DRIVER=2 (the two interconnects above).

## Not proven (do not over-claim)

- Booting on real surya hardware. Hybrid-QEMU success proves the Image
  + surya DTB structure execute on an ARMv8 virt platform; it says
  nothing about Qualcomm drivers against real MMIO/clocks/PMICs.
- The committed AnyKernel zip's `dtb` was rebuilt from the fixed DTS
  with the dtb-only fallback (`build_dtb_only.py`: kernel-style
  `gcc -E` + Zephyr dtlib + this directory's FDT emitter, because the
  sandbox has no flex/bison to build the kernel dtc). A semantic
  tree-compare against the previous dtc-built blob shows exactly the
  intended changes (added `/psci`, removed `/psi`, three `reg` fixes,
  watchdog `status`), no `__symbols__` node (dtc `-@` artefact the
  kernel does not need), and the hybrid tests above pass unchanged
  with the new dtb. `Image.gz` in the zip is byte-identical to the
  previous build (DTS edits cannot affect the kernel binary). The
  canonical full rebuild (`scripts/surya/build.sh zip`) still needs
  the clang/host toolchain bootstrapped in a fresh sandbox.
- One builder lesson, observed the hard way: hybrid-building from a
  dtb that already has `/psci` must *replace* that node, not append a
  second one — duplicate node names make QEMU refuse the DTB at
  startup (`qemu_fdt_add_subnode: Failed to create subnode /psci:
  FDT_ERR_EXISTS`). `make_hybrid_dtb.py` now replaces existing psci
  nodes.
- Display/camera/GPU/audio/USB3/touch drivers for SM7150 do not exist
  in this tree at all (stage-1 scope, unchanged by this work).

## Reproduce

```
WORK=/tmp/surya-qemu-test scripts/surya/qemu-test/run-qemu-test.sh
```

Runs tests 1–2, hybrids A/B/C, and the sync audit; writes logs to
`scripts/surya/qemu-test/logs/`. Needs: curl (npm registry), gcc,
python3, `pip install keystone-engine`.
