"""验收用：打印几条原档日期换算结果，和中研院"两千年中西历转换"对过的答案并排。双击 scripts/验收_日期换算.bat 运行。"""
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import date_conv as d  # noqa: E402

print("原档日期换公历（右边是中研院的答案，左右应该一模一样）\n")
with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    for t, want in [("萬曆三十五年三月初三", "1607-03-30"), ("天命元年正月初一", "1616-02-17"),
                    ("天命三年閏四月戊辰", "1618-06-02"), ("天聰五年閏十一月甲辰", "1631-12-27"),
                    ("崇德元年四月乙酉", "1636-05-15")]:
        print(f"{t:　<12}  算出 {d.to_gregorian(t)}   中研院 {want}")
print("\n下面这条应该提示\"越界\"（崇德是那年四月十一才改元的）：")
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter("always")
    r = d.to_gregorian("崇德元年正月初一")
print(f"崇德元年正月初一  算出 {r}   提示：{w[0].message if w else '（没有提示，不对）'}")
