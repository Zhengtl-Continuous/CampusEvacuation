# 校园人群疏散仿真与应急预案评估系统

综合实训项目。桌面程序，Python + PyQt6 + SQLite，仿真用 Mesa 搭的“社会力 + 元胞自动机”模型。

## 运行环境

- Windows 10/11，Python 3.10 以上（我们用的是 3.14）
- 依赖装一下：

```
pip install -r requirements.txt
```

国内装得慢的话加清华源：`pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple`

## 启动

双击 `启动.bat`，或者在这个目录下：

```
python main.py
```

第一次运行会自动建库（`data/evac.db`）并写入演示数据。想从头开始的话把 `data` 文件夹删掉再启动就行。

## 演示账号

| 账号 | 密码 | 角色 | 说明 |
|---|---|---|---|
| admin | admin123 | 管理员 | 用户、参数、审计日志、基础数据 |
| baowei | 123456 | 保卫处 | 维护建筑出口、审核、确认演练结果 |
| zuzhi | 123456 | 活动组织方 | 校学生会，登记人群、编预案 |
| zuzhi2 | 123456 | 活动组织方 | 社团联合会，用来演示只能看本单位数据 |
| xiaofang | 123456 | 消防 | 发起仿真、标记瓶颈 |

## 演示流程（大概 5 分钟）

1. `zuzhi` 登录，人群登记里新增一场活动，提交审核（人数超过出口容量会被拦住）
2. `baowei` 登录，审核通过；预案管理里审核组织方提交的预案
3. `xiaofang` 登录，仿真任务里选“体育馆 / 2026 迎新晚会”，勾 3 个预案，点开始仿真，看三个进度条一起跑
4. 瓶颈分析里看热力图、回放，逐个标记瓶颈，全部标完后提交保卫处确认
5. `baowei` 登录，在瓶颈分析里确认结果；预案对比里选同一场活动，看推荐方案
6. 统计报表、导出 Excel、打印预览；`admin` 登录看审计日志

## 目录

```
main.py            程序入口
config.py          路径、权限表、默认参数
db.py              建表和数据库操作
sim/               仿真计算（不依赖界面，子进程里跑）
  floor.py         网格和到出口的距离场（NetworkX）
  model.py         Mesa 模型：元胞自动机 + 社会力
  bottleneck.py    瓶颈识别
  worker.py        进程池里执行的任务函数
services/          业务逻辑和校验
  common.py        异常、权限、审计、流转记录、参数
  basic.py         建筑、出口、人群登记、容量校验
  plan.py          预案和版本
  sim.py           仿真任务、瓶颈标记、结果确认、预案对比
  runner.py        进程池 + 线程池 + 共享队列的调度
  stats.py         看板、待办、统计报表
  users.py         登录、用户、审计日志查询
  excel.py         Excel 导入导出、附件
  seed.py          演示数据
ui/                PyQt6 界面，每个菜单一个文件
tests/test_flow.py 业务流程测试，python tests/test_flow.py
templates/         Excel 导入模板
data/              数据库、仿真结果、附件（运行时生成）
```
