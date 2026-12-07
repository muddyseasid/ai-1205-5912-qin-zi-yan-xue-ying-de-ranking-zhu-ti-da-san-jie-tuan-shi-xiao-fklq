# SPEC：亲子研学营地精排与主题打散截团时效重排规范

## 1. 业务目标与阶段定位

- **所属阶段**：精排重排与多样性-时效约束
- **处理对象**：家长周末亲子研学营地候选列表、实时剩余名额、成团门槛人数与截团时间戳
- **输出结果**：学科主题连续不连屏、含临近成团余位提权且排除已截团/售罄营地的终排推荐清单

## 2. 端到端重排流水线

1. **M1 营地画像编码 (`camp_profile_encoder`)**：
   - 将中文/英文主题别名映射至 `astronomy`、`intangible_heritage`、`natural_history`、`field_robotics`、`marine_ecology`。
   - 校验 `camp_id` 非空且不重复、`remaining_seats >= 0`、`open_ts < cutoff_ts`；对 `NaN`/`Inf` 数值执行边界钳位。
   - 空输入返回 `is_empty=True, degraded_mode=True` 的空批次对象。
2. **M2 家长点击与成团估计 (`parent_click_estimator`)**：
   - 使用截断逆倾向权重 `w_ips = 1 / max(p(pos), min_propensity_clip)` 消除历史曝光位置偏差。
   - 结合家长子女年龄段匹配、预算匹配与主题偏好计算原始 logit，按 `ood_z_threshold` 检出 OOD 异常项并置为保守先验。
   - 通过局部极值平移 Softmax 与温度系数 `temperature` 生成稳定概率分布。
   - 若批次 `ood_ratio > max_ood_ratio`，触发熔断标志并通知 M6 切换至保守策略。
3. **M4 截团窗口与成团提权 (`cutoff_boost_timer`)**：
   - 按半开区间 `[open_epoch, cutoff_epoch)` 判定有效性：`now < open` 标记 `not_open`，`now >= cutoff` 标记 `expired`，`remaining_seats <= 0` 标记 `sold_out`。
   - 家庭整单可订校验：会话 `party_size` 给出一起报名的孩子数，`remaining_seats < party_size` 标记 `insufficient_party_seats` 并剔除，且不产生任何提权。
   - 成团经济量：`group_gap = max(0, min_group_size - enrolled_count)`、`fillable_by_party = min(party_size, remaining_seats)`；仅当 `fillable_by_party >= group_gap`（`seats_can_fill_gap`）时，近成团冲刺分（缺口在 `near_group_gap` 内）与余位稀缺分才生效。余位不足以补齐成团缺口时，近成团与余位紧张均不给营地加分，避免“差两人却只剩一席也冲到第一”的失真。
   - 已成团营地（`group_gap == 0`）获得确定性 `formed_group_boost` 且无流团风险，排序上优先于未成团营地，降低退款；差一两人即可开班且可补齐的营地仍保留近成团曝光。
   - 流团风险 `flow_risk` 按未补齐缺口占比与截团紧迫度计算，既折算 `flow_risk_penalty` 降权，又上卷至 M5 主题权重。
4. **M5 主题槽位配额守恒 (`group_seat_conserver`)**：
   - 采用最大余额法按主题权重与供给数分配 `target_total = min(slate_size, eligible_count)` 个槽位，当单主题上限导致未满额时逐轮松弛上限至实际可用供给，确保总分配数严格守恒。
   - M5 订阅 M6 的 `config_hash` 广播：按主题聚合 M4 的 `flow_risk`，以 `1 - flow_risk_weight_sensitivity * flow_risk` 折减对应主题权重后再做最大余额分配；权重变更产生新哈希，旧配额计划与 M3 打散排位同步失效。
5. **M3 学科主题打散 (`subject_scatter_guard`)**：
   - 依据 `scatter_window` 滑动历史窗抑制同主题连续出现，优先选择未违反窗口约束的最高分主题候选，在适龄段切换时给予 `age_band_diversity_bonus`。
6. **M7 审计档案与原子快照 (`camp_rank_archive`)**：
   - 校验终排结果携带的 `config_hash` 与当前激活策略一致后写入 SQLite WAL `camp_rank_archives` 表，并支持通过 `tempfile + os.replace` 原子导出 JSON 快照。
7. **M6 策略版本库与哈希广播 (`camp_strategy_store`)**：
   - 使用 `BEGIN IMMEDIATE` 与 `expected_version` 乐观锁执行策略发版、回滚与熔断降级，成功后同步向 M3、M4、M7 广播新 `config_hash`。

## 3. CLI 与 HTTP 接口规范

### CLI 子命令（`python -m study_camp_rank.cli`）

- `demo [--db-path PATH]`：运行标准周末研学营地目录重排演示。
- `degraded [--db-path PATH]`：运行空列表与异常脏数据降级韧性演示。
- `rerank-camps --catalog PATH [--session PATH] [--export-snapshot PATH] [--db-path PATH]`：执行离线 JSON 目录重排并可选原子导出快照。
- `update-strategy --expected-version N [--params-json JSON | --rollback-to REV] [--db-path PATH]`：执行策略发版或回滚并打印广播回执。

### HTTP 接口（`python -m study_camp_rank.server`）

- `GET /healthz`：返回服务状态、SQLite `journal_mode`、当前激活 `active_revision` 与 `config_hash`。
- `GET /routes`：返回全部接口路由目录。
- `POST /api/v1/camp/rerank`：接收 `{"camps": [...], "session": {...}}`，返回终排结果与审计摘要。
- `POST /api/v1/camp/strategy/publish`：乐观锁发版（版本冲突返回 HTTP 409）。
- `POST /api/v1/camp/strategy/rollback`：乐观锁回滚至指定历史版本（版本冲突返回 HTTP 409，目标不存在返回 HTTP 404）。
- `GET /api/v1/camp/archive/recent?limit=20`：分页查询近期终排审计档案。
