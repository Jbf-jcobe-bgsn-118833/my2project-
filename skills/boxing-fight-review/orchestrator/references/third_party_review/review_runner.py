"""
third_party_review 子skill入口脚本
路径：scripts/sub_skills/third_party_review/review_runner.py
安全约束：只读 skill 与批次，仅写输出目录 markdown，禁止修改源文件

适配豆包 Agent 运行环境（三选项交互）：
  A：交给宿主 Agent 调用当前对话可用免费模型（脚本不自行发起网络请求）
  B：输出标记 + 上下文，供外部预先配置好的 LLM-SDK 处理
  C：跳过 AI，输出草稿报告，完整保留 prompt + 上下文
--skip-llm 等价 C 模式，用于自动化调试。
"""
import argparse
from pathlib import Path
from datetime import datetime
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def load_text(p: Path) -> str:
    """读取文本文件；文件不存在或读取异常时返回兜底提示，不抛异常。"""
    if not p.exists():
        return "[文件不存在]"
    try:
        with open(p, "r", encoding="utf-8") as f:
            return f.read()
    except OSError as exc:
        return f"[文件读取失败: {exc}]"


def print_ai_hint() -> None:
    print("=" * 70)
    print("⚠️ 【重要提示】本评审报告生成环节需要使用大模型 AI 能力。")
    print("请选择使用模式：")
    print("  [A] 使用当前豆包对话可用的免费模型（推荐，无需额外 API Key）")
    print("  [B] 使用外部配置的 LLM-SDK（需要提前配置好）")
    print("  [C] 跳过 AI 调用，仅输出占位草稿报告（附带 prompt 和上下文）")
    print("=" * 70)


def get_user_choice() -> str:
    while True:
        sel = input("请输入选择 [A/B/C]：").strip().upper()
        if sel in ("A", "B", "C"):
            return sel
        print("输入无效，请重新输入 A / B / C")


def main() -> None:
    parser = argparse.ArgumentParser(description="第三方评审子skill（豆包 Agent 版）")
    parser.add_argument("--batch-dir", required=True, type=Path, help="待评审批次目录")
    parser.add_argument("--out-dir", required=True, type=Path, help="输出报告目录，仅在此目录写文件")
    parser.add_argument("--skip-llm", action="store_true", help="等价 C：跳过 AI，输出占位草稿报告，无需交互")
    args = parser.parse_args()

    batch_dir: Path = args.batch_dir.resolve()
    out_dir: Path = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # 安全校验：禁止输出目录等于 skill 根目录或批次源目录，防止误覆盖源文件
    if out_dir == PROJECT_ROOT or out_dir == batch_dir:
        print("ERROR: out-dir 不能等于 skill 根目录或者原始批次目录，防止误覆盖源文件")
        sys.exit(1)

    if not batch_dir.exists():
        print(f"ERROR: 批次目录不存在 {batch_dir}")
        sys.exit(1)

    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    batch_id = batch_dir.name
    report_name = f"third-party-review-report-{batch_id}_{ts}.md"
    report_out = out_dir / report_name

    # 评审 system prompt（同目录 review_prompt.md）
    prompt_path = Path(__file__).parent / "review_prompt.md"
    prompt_text = load_text(prompt_path)

    # 批次与 skill 关键产物上下文
    ib_path = batch_dir / "issue-batch.json"
    gate_path = batch_dir / "gate-report.md"
    ledger_path = PROJECT_ROOT / "ledger" / "skill-ledger.md"
    coach_guide = PROJECT_ROOT / "references" / "coach-frame-selection-guide.md"

    context = {
        "batch_id": batch_id,
        "timestamp": ts,
        "system_prompt": prompt_text,
        "issue_batch": load_text(ib_path),
        "gate_report": load_text(gate_path),
        "ledger": load_text(ledger_path)[:3000],
        "coach_guide": load_text(coach_guide)[:2000],
    }

    if args.skip_llm:
        user_choice = "C"
    else:
        print_ai_hint()
        user_choice = get_user_choice()

    header = f"""# third-party-review-report-{batch_id}_{ts}
> ⚠️子skill仅输出参考报告，不会自动修改 skill 本体、不会改写批次产物。
> 批次ID: {batch_id}
> 生成时间: {ts}
"""

    def build_context_block() -> str:
        return f"""
### System Prompt
```markdown
{context['system_prompt']}
```
### 业务上下文
```
batch_id: {context['batch_id']}
{context['issue_batch']}
{context['gate_report']}
{context['ledger']}
{context['coach_guide']}
```
"""

    if user_choice == "A":
        body = """
## 📌模式 A：豆包对话内置免费模型
> 标记：`NEED_AGENT_LLM`
> 脚本不发起网络请求，由豆包 Agent 宿主调用当前对话可用免费模型。
""" + build_context_block()
        full = header + body
        with open(report_out, "w", encoding="utf-8") as f:
            f.write(full)
        print(f"✅【A模式】标记+prompt+上下文已写入 → {report_out}")
        sys.exit(0)

    elif user_choice == "B":
        body = """
## 📌模式 B：外部 LLM-SDK
> 标记：`NEED_EXTERNAL_LLM_SDK`
> 脚本输出素材，交由外部预先配置好的 LLM-SDK 处理。
""" + build_context_block()
        full = header + body
        with open(report_out, "w", encoding="utf-8") as f:
            f.write(full)
        print(f"✅【B模式】SDK素材已写入 → {report_out}")
        sys.exit(0)

    elif user_choice == "C":
        body = """
## 📌模式 C：跳过 AI，草稿报告
> 未调用任何大模型，下面是可复制的 prompt 和上下文。
""" + build_context_block()
        full = header + body
        with open(report_out, "w", encoding="utf-8") as f:
            f.write(full)
        print(f"✅【C模式】草稿报告已写入 → {report_out}")
        sys.exit(0)


if __name__ == "__main__":
    main()
