# 出版样式和数据标记

先看原始记录与工单。以下为配置说明，实际列名、单位、数值和图注必须有证据。

## 数据结构

- 长表每行一个测量值，类别列或数值列用 x_column，实测列用 y_column，分组用 series_column。where 仅接受列名到精确原值的对象。组名或面板 ID 必须唯一，图例必须可以区分所有系列。
- 宽表的每个数值列代表一个系列，且共享单位。将这些列的真实列名按展示顺序放入面板 wide_columns，第一项也填入 y_column。系列标识用列名。不要同时填 series_column、区间、样本量、统计标记或箱线字段。键含单元格地址，同一行的多个系列可单独查回。工作簿中写明 sheet 与从 1 开始的 header_row，保留物理行号。
- 箱线图使用 kind=boxplot，x_scale=category，字段依次为 lower_column、q1_column、y_column（中位数）、q3_column、upper_column。须线规则写入 interval_label，并注明材料定位。五数须有序且齐全，整列组合全缺失保留为 NA。不会从原始观测计算分位数、离群点或须线。其他图型的上下界也必须是已提供的绝对端点。单列 SD、SE 或区间半宽不能当作绝对端点。
- 已报告的正整数样本量由 n_column 指定。原表列如含显著性符号，指定 symbol_column，symbol_key 必须逐字摘自面板引用的证据，逐条确认各个符号、比较对象和阈值。缺失标记不可解释为不显著。脚本仅检查标记存在于原文并照录，不执行检验。注释列要求 show_values=true。所有数值与样本量均可查回原表。
- 图中需要逐个数字时明确指定 show_values=true。未指定时，面板超过 32 行且无样本量或标记列则只绘数据图元。单面板超过 300 行的逐值标注需要分面。凡有明确要求，不能为消除重叠而擅自删掉标签。缺失点中断连接，无法定位的缺失横坐标保留在映射表。
- 单面板热图使用 rules/ir.md 末尾的独立协议，不接受上述多系列、过滤、共轴、箱线和样式字段。已有 SVG 使用 edit 模式。

## 可复用的样式

以下对象可放入 chart.style，按真实工单选择。也可只写字符串 paper、print 或 talk。默认 paper 面向论文，print 使用灰阶为主的色板，talk 放大基础字号和数据线宽。三种均为 RGB。

```json
{"preset":"paper","font_pt":8,"line_pt":1.2,"grid":true,"dash":true,"palette":["#165A83","#C2502B","#087865"]}
```

font_pt 控制正文基准和数值标签，标题更大。line_pt 控制折线和折线图例，误差棒、轴线与边框独立。面板 legend_position 可取 right、bottom，或单系列 none。显式 chart.series 的颜色优先。chart.columns 指定面板列数。面板增加 title 和 panel_label，默认用 A、B 等编号。chart.share_x 或 share_y 只对同单位、刻度类型和方向的轴应用同一范围。显式 domain 优先，互相矛盾会被拦截。共享范围仍须目视核对各面板绘图区与图例占位。

检查 layout_audit.json 中的 text_intersections、outside、unresolved 和各标签 penalty。字宽按本机字体估算，具体显示以实际 PNG 和 PDF 为准。优先调图例位置、分面排布和允许范围内的画布尺寸。再依工单缩短非科学性标题或调字号。核对单位、线色、虚实与零基线。必要时保留未解决项，勿通过手改 JSON 放行。

## 图元查询

读 data_map.json 的 mark_to_data_keys 与 source_cell_to_marks。lookup.py 的 --mark 对折线段返回两端的 records，单图元同时保留 record。--cell 形如 'S1|sheet|B3'，按实际编号替换。观察点、箱体、中位线、端帽、缺失标记、数值标签均与数据记录相连。记录级索引覆盖该行参与作图的字段，具体值见 cells 中各角色。坐标轴、图例和文字说明按面板与 evidence_ids 核对。
