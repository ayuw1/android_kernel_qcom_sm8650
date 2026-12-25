# surya DTS <-> driver <-> config sync audit

DTS files scanned: arch/arm64/boot/dts/qcom/sm7150.dtsi, arch/arm64/boot/dts/qcom/sm7150-xiaomi-surya.dts, arch/arm64/boot/dts/qcom/pm6150.dtsi
Nodes parsed: 95; distinct compatibles: 54; nodes with compatible: 64

## Structural checks

- WARN: timer PPI order in DTS: 1,2,3,0 (mainline Qualcomm pattern is 1,2,3,0; QEMU virt uses 13,14,11,10)
- WARN: /memory reg is all-zero: RAM map relies on the bootloader (ABL) filling it; raw boot without bootloader patch would see no memory
- WARN: INFO: serial0 alias -> /soc/serial@a88000 (qcom,geni-debug-uart) OK

## Node verdicts (only nodes with a compatible)

| node | compatible(s) | status | verdict |
|---|---|---|---|
| /cpus/cpu@0 | arm,cortex-a55 | okay(default) | ARCH |
| /cpus/cpu@0/l2-cache | arm,arch-cache | okay(default) | ARCH |
| /cpus/cpu@100 | arm,cortex-a55 | okay(default) | ARCH |
| /cpus/cpu@100/l2-cache | arm,arch-cache | okay(default) | ARCH |
| /cpus/cpu@200 | arm,cortex-a55 | okay(default) | ARCH |
| /cpus/cpu@200/l2-cache | arm,arch-cache | okay(default) | ARCH |
| /cpus/cpu@300 | arm,cortex-a55 | okay(default) | ARCH |
| /cpus/cpu@300/l2-cache | arm,arch-cache | okay(default) | ARCH |
| /cpus/cpu@400 | arm,cortex-a55 | okay(default) | ARCH |
| /cpus/cpu@400/l2-cache | arm,arch-cache | okay(default) | ARCH |
| /cpus/cpu@500 | arm,cortex-a55 | okay(default) | ARCH |
| /cpus/cpu@500/l2-cache | arm,arch-cache | okay(default) | ARCH |
| /cpus/cpu@600 | arm,cortex-a76 | okay(default) | ARCH |
| /cpus/cpu@600/l2-cache | arm,arch-cache | okay(default) | ARCH |
| /cpus/cpu@700 | arm,cortex-a76 | okay(default) | ARCH |
| /cpus/cpu@700/l2-cache | arm,arch-cache | okay(default) | ARCH |
| /cpus/l3-cache | arm,arch-cache | okay(default) | ARCH |
| /soc | simple-bus | okay(default) | OK |
| /soc/reserved-memory/qseecom_region@9e400000 | shared-dma-pool | okay(default) | OK |
| /soc/interrupt-controller@17a00000 | arm,gic-v3 | okay(default) | OK |
| /soc/interrupt-controller@b220000 | qcom,sm6150-pdc<br>qcom,pdc | okay(default) | OK |
| /soc/timer | arm,armv8-timer | okay(default) | OK |
| /soc/psci | arm,psci-1.0 | okay(default) | OK |
| /soc/sleep-clk | fixed-clock | okay(default) | OK |
| /soc/xo-board | fixed-clock | okay(default) | OK |
| /soc/rsc@18200000 | qcom,rpmh-rsc | okay(default) | OK |
| /soc/rsc@18200000/bcm_voter | qcom,bcm-voter | okay(default) | OK |
| /soc/rsc@18200000/qcom,rpmhclk | qcom,sm6150-rpmh-clk | okay(default) | OK |
| /soc/clock-controller@100000 | qcom,sm6150-gcc | okay(default) | OK |
| /soc/clock-controller@ad00000 | qcom,sm6150-camcc | okay(default) | OK |
| /soc/clock-controller@af00000 | qcom,sm6150-dispcc | okay(default) | OK |
| /soc/clock-controller@5090000 | qcom,sm6150-gpucc | okay(default) | OK |
| /soc/clock-controller@ab00000 | qcom,sm6150-videocc | okay(default) | OK |
| /soc/cache-controller@9200000 | qcom,sm6150-llcc | okay(default) | OK |
| /soc/interconnect@1620000 | qcom,sm6150-system_noc | okay(default) | OK |
| /soc/interconnect@1500000 | qcom,sm6150-config_noc | okay(default) | OK |
| /soc/interconnect@16e0000 | qcom,sm6150-aggre1_noc | okay(default) | OK |
| /soc/interconnect@1700000 | qcom,sm6150-aggre2_noc | okay(default) | NO-DRIVER |
| /soc/interconnect@80a8000 | qcom,sm6150-compute_noc | okay(default) | NO-DRIVER |
| /soc/interconnect@9160000 | qcom,sm6150-dc_noc | okay(default) | OK |
| /soc/interconnect@9680000 | qcom,sm6150-gem_noc | okay(default) | OK |
| /soc/interconnect@1740000 | qcom,sm6150-mmss_noc | okay(default) | OK |
| /soc/interconnect@0 | qcom,sm6150-mc_virt | okay(default) | OK |
| /soc/interconnect-camnoc-virt | qcom,sm6150-camnoc_virt | okay(default) | OK |
| /soc/interconnect@18321000 | qcom,sm8150-osm-l3 | okay(default) | DRIVER-DISABLED |
| /soc/cpufreq@18323000 | qcom,cpufreq-hw | okay(default) | OK |
| /soc/spmi@c440000 | qcom,spmi-pmic-arb | okay(default) | OK |
| /soc/pinctrl@3400000 | qcom,sm6150-pinctrl | okay(default) | OK |
| /soc/serial@a88000 | qcom,geni-debug-uart | okay | OK |
| /soc/i2c@a8c000 | qcom,geni-i2c | okay | OK |
| /soc/phy@1d87000 | qcom,sm8150-qmp-ufs-phy | disabled | DISABLED-IN-DTS |
| /soc/ufshc@1d84000 | qcom,sm8150-ufshc<br>qcom,ufshc<br>jedec,ufs-2.0 | disabled | DISABLED-IN-DTS |
| /soc/mmc@8804000 | qcom,sdm845-sdhci<br>qcom,sdhci-msm-v5 | okay | OK |
| /soc/watchdog@17c10000 | qcom,apss-wdt-sm8150 | disabled | DISABLED-IN-DTS |
| /soc/power-controller@1820000 | qcom,sm6150-aoss-qmp | okay(default) | OK |
| /soc/rng@18320000 | qcom,prng | okay(default) | OK |
| /soc/spmi@c440000/pmic@0 | qcom,pm6150<br>qcom,spmi-pmic | okay(default) | OK |
| /soc/spmi@c440000/pmic@0/pon@800 | qcom,pm8998-pon | okay(default) | OK |
| /soc/spmi@c440000/pmic@0/pon@800/pwrkey | qcom,pm8941-pwrkey | okay(default) | OK |
| /soc/spmi@c440000/pmic@0/temp-alarm@2400 | qcom,spmi-temp-alarm | okay(default) | OK |
| /soc/spmi@c440000/pmic@0/adc@3100 | qcom,spmi-adc5 | okay(default) | OK |
| /soc/spmi@c440000/pmic@0/adc-tm@3500 | qcom,spmi-adc-tm5 | disabled | DISABLED-IN-DTS |
| /soc/spmi@c440000/pmic@0/gpios@c000 | qcom,pm6150-gpio<br>qcom,spmi-gpio | okay(default) | OK |
| /soc/spmi@c440000/pmic@1 | qcom,pm6150<br>qcom,spmi-pmic | okay(default) | OK |

## Compatibles with no enabled driver (detail)

- `arm,arch-cache` -> ARCH (no drivers/ hit)
- `arm,cortex-a55` -> ARCH (no drivers/ hit)
- `arm,cortex-a76` -> ARCH (no drivers/ hit)
- `jedec,ufs-2.0` -> NO-DRIVER (no drivers/ hit)
- `qcom,apss-wdt-sm8150` -> NO-DRIVER (no drivers/ hit)
- `qcom,pm6150` -> NO-DRIVER (no drivers/ hit)
- `qcom,sm6150-aggre2_noc` -> NO-DRIVER (no drivers/ hit)
- `qcom,sm6150-compute_noc` -> NO-DRIVER (no drivers/ hit)
- `qcom,sm6150-pdc` -> NO-DRIVER (no drivers/ hit)
- `qcom,sm8150-osm-l3` -> DRIVER-DISABLED (CONFIG_INTERCONNECT_QCOM_OSM_L3)
- `qcom,sm8150-ufshc` -> NO-DRIVER (no drivers/ hit)
- `qcom,spmi-gpio` -> NO-DRIVER (no drivers/ hit)

Verdict counts: ARCH=17, DISABLED-IN-DTS=4, DRIVER-DISABLED=1, NO-DRIVER=2, OK=40
Structural errors: 0; warnings: 3
