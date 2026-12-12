# CleanPressure 接口规范

输入包含批次、区域、主压差、走廊参考、便携参考、修订和来源。主压差减走廊为 primary delta；与便携参考偏差超过 1 Pa 视为偏置。

`zone_scoped` 放行完整且修正压差≥10 Pa 的区域；`suite` 在缺区时全封闭。释放票按 plan/zone 唯一，门禁重复调用返回原回执，规则代必须活动。
