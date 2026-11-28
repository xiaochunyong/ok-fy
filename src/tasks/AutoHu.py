

from ok import TriggerTask

class AutoHu(TriggerTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "自动加虎"
        self.description = ""
        self.instructions = """<a href="https://github.com/ok-oldking/ok-py">ok-py</a>"""
        self.default_config.update({
            "人数": 8,
            "虎技能": "F1",
            "虎CD": 300,
            "X坐标": 90,
            "Y坐标": 125,
            "递增Y坐标": 25,
        })
        self.config_description.update({
            "人数": "队伍人数",
            "虎CD": "虎技能施放的间隔",
            "X坐标": "队伍中第一个人名的X坐标，可以用截图工具测量",
            "Y坐标": "队伍中第一个人名的Y坐标，可以用截图工具测量",
            "递增Y坐标": "队伍中第二个人名与第一个人名的高度差距，可以用截图工具测量",
        })


        self.trigger_interval = 300
        self.trigger_count = 0

    def run(self):
        self.log_info(f'AutoHu run {self.trigger_count}')
        count = self.config["人数"]
        skill_key = self.config["虎技能"]
        x = self.config["X坐标"]
        y = self.config["Y坐标"]
        y_inc = self.config["递增Y坐标"]
        self.ensure_in_front()
        for i in range(count):
            self.move(x, y + i * y_inc)
            self.send_key(skill_key)
            self.sleep(3)
            self.log_info(f"给第{i+1}个加虎了")
