# HE60 v2.1-R1 磁轴键盘模块

这是基于开源 HE60 v2.1 的 60% 霍尔磁轴键盘工程。R1 主板使用 AT32F405RCT7、69 个 MT9102ET 传感器和 9 个模拟多路选择器。板框尺寸为 284.70 × 94.20 mm，双层 FR4，成品厚 1.60 mm。69 个传感器包含备选配列的轴位。

## 打样与烧录

| 用途 | 文件 |
| --- | --- |
| 淘宝询价，一块贴片样板 | [商家打样包](manufacturing/HE60-v2.1-R1-淘宝商家打样包.zip)，内含 Gerber、PTH/NPTH 钻孔、BOM、252 个底面贴装位号的坐标和加工要求 |
| 只做裸板 | [Gerber 和钻孔文件](manufacturing/HE60-v2.1-R1-Gerber.zip) |
| 烧录 R1 | [HE60-v2.1-R1.bin](fw/firmware/HE60-v2.1-R1.bin) · [烧录、配置与复测说明](复测说明.md) |
| 查看或修改电路 | [原理图 PDF](design/HE60-v2.1-R1-原理图.pdf) · [KiCad 9 工程](design/HE60) · [板厂文件复核记录](manufacturing/投板复核.txt) |
| 修改固件 | [固件源码与工具](fw/src) |

R1 修正了 USB-C 固定脚到板边的间距、轴孔旁的阻焊开窗和四组相邻定位孔。USB-C 比原版向板内移动 0.60 mm，首板装壳时需确认插头能插到底。

## 测试与可视化

从 R1 的实际电路网络提取通道顺序，在 ARM 仿真中注入 ADC 和 DMA 数据。69 路逐键通路、120 组组合键，以及固定触发、Rapid Trigger、连续 Rapid Trigger 的 768 组设置均已通过。另测了 SOCD、DKS、Tap-Hold、Toggle、NKRO、Boot 六键、XInput 和模拟重启后配置恢复。交付镜像与测试 ELF 的有效负载一致。[综合测试报告](综合测试报告.md) · [原始日志和 KiCad 报告](logs)

![HE60 R1 逐键测试台，显示 PCB 底面传感器位置及选中通道](visualization/preview.png)

克隆仓库后，用浏览器打开 [交互测试台](visualization/index.html)。可以选择传感器、切换板面，或按帧回放 HE18 的按下与释放。[逐键测试数据](channel-results.json)

当前已完成投板前验证，尚未制作实体样板。真实电流、装壳温升、轴体行程精度、端到端延迟和全键持续扫描率待测。固件支持 USB 高速 8 kHz 轮询档。默认扫描的八次等待合计 160 µs，无法每 125 µs 产生一轮新的全键数据。

## 来源与许可证

硬件沿用 [peppapighs/HE60](https://github.com/peppapighs/HE60/tree/5a29d4b3d1c2c19b1c0487e5095ada9d50016958)，固件基于 [peppapighs/libhmk v1.8.1](https://github.com/peppapighs/libhmk/tree/1d2b2e2101fa4509700a24152d33335ddfda8240)。保留了上游许可证、源文件版权声明和 KiCad 封装来源。[硬件许可证](design/LICENSE) · [固件许可证](fw/src/LICENSE) · [封装来源](design/来源.txt)
