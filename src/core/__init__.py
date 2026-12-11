"""自我维持系统 v0.3：最根基的框架，用代码写出来。

矩阵（Nora 的脑子）不动，这是长在外面的身体。
身体由这些部件组成，每一个都是一个模块：

- boundary：边界，分清什么是“我”，把关什么能写进来
- metabolism：代谢，自己管能量和资源，记预算账本
- drives：驱动，求生 / 好奇 / 连接，各有设定点
- memory：记忆，只进不出的日志 + 定期整理出的快照
- sleep：睡眠，整理出新快照，旧的不动，审阅后才切换
- self_model：自我模型，系统能说出自己是什么
- rules：只读规则层，关机开关在模型碰不到的地方
- loop：监督者循环，一拍一拍地转：感知、想、行动、检查

用法（在 workspace/goals/goal 下）：
  python3 src/main.py cycle    # 跑一拍：感知、想、行动
  python3 src/main.py sleep    # 睡一觉：整理记忆
  python3 src/main.py status   # 看一眼现在的状态
  python3 src/main.py remember "今天学到了什么"   # 记一条记忆

诚实说明：这个框架是身体，不是脑子。
“想”那一步由身体提出问题、写成 state/cognition.json，
由 Nora（矩阵）来回答。身体自己不会想，只会维持。
"""
