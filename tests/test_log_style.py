import unittest

from jww_to_dwg.log_style import log_tag_for_message


class LogStyleTests(unittest.TestCase):
    def test_clean_conversion_summary_uses_success_style(self) -> None:
        self.assertEqual(log_tag_for_message("========== 转换结果 =========="), "log_success")
        self.assertEqual(
            log_tag_for_message("文件：共 1 个，成功 1 个，失败 0 个。"),
            "log_success",
        )
        self.assertEqual(
            log_tag_for_message("套图框：识别临时图框矩形 7 个，尺寸符合 7 个，已套上 7 个。"),
            "log_success",
        )
        self.assertEqual(
            log_tag_for_message(
                "图签回写：应回写 56 项，成功 56 项，缺少 0 项，未对应单行文字 0 条。"
            ),
            "log_success",
        )
        self.assertEqual(log_tag_for_message("完成：成功 1，失败 0"), "log_success")
        self.assertEqual(
            log_tag_for_message("图签锚点写字：应写 88 处，成功 88 处，未匹配 0 处。"),
            "log_success",
        )

    def test_actual_failure_uses_error_style(self) -> None:
        self.assertEqual(log_tag_for_message("  !! 失败：something"), "log_error")
        self.assertEqual(log_tag_for_message("文件：共 1 个，成功 0 个，失败 1 个。"), "log_error")
        self.assertEqual(
            log_tag_for_message("  !! 套图框：共有 2 个临时图框框套失败（尺寸与外部 CAD 图框不符）。"),
            "log_error",
        )
        self.assertEqual(
            log_tag_for_message("图签回写：应回写 8 项，成功 6 项，缺少 2 项，未对应单行文字 0 条。"),
            "log_error",
        )
        self.assertEqual(log_tag_for_message("!! NK6-07.dwg 拆分失败：locked"), "log_error")
        self.assertEqual(
            log_tag_for_message("图签锚点写字：应写 96 处，成功 88 处，未匹配 8 处。"),
            "log_error",
        )

    def test_pdf_cjk_ttf_fallback_uses_error_style(self) -> None:
        self.assertEqual(
            log_tag_for_message(
                "!! PDF 汉字未使用 SHX 大字体描边渲染（未找到用户指定的大字体文件 hztxt.shx），"
                "已不得已改用 系统 TTF，与 CAD 显示不一致；请检查「文字设置」中的字体文件路径。"
            ),
            "log_error",
        )

    def test_warning_uses_red_warning_style(self) -> None:
        self.assertEqual(log_tag_for_message("警告：仍有 3 个 INSERT 图元未展开，已跳过。"), "log_warning")
        self.assertEqual(
            log_tag_for_message("未找到用户指定的 JWW 临时图框线（图层 0）。"),
            "log_warning",
        )
        self.assertEqual(
            log_tag_for_message("已勾选图框外边的图形不转换，但未识别到图框，图形仍全部转换。"),
            "log_warning",
        )
        self.assertEqual(
            log_tag_for_message("提示：存在 2 类暂不支持的图元类型：['HATCH']"),
            "log_warning",
        )

    def test_problem_reports_use_error_style(self) -> None:
        self.assertEqual(
            log_tag_for_message("  !! CAD 未能关闭文档：call was rejected by callee"),
            "log_error",
        )
        self.assertEqual(
            log_tag_for_message("  !! 未能删除已回写的图签文字（1A）：locked"),
            "log_error",
        )
        self.assertEqual(
            log_tag_for_message("!! 无法读取配置文件 app_config.json：Expecting value"),
            "log_error",
        )
        self.assertEqual(
            log_tag_for_message("  !! DXF 写出时跳过 4 个无法识别的图元。"),
            "log_error",
        )
        self.assertEqual(
            log_tag_for_message(
                "  -> DXF 已生成：写出 100 个，跳过 4 个；尺寸线 0 条"
            ),
            "log_error",
        )

    def test_key_statements_use_bold_key_style(self) -> None:
        self.assertEqual(log_tag_for_message("程序已启动。运行日志每次启动时自动清空。"), "log_key")
        self.assertEqual(log_tag_for_message("开始批量转换。"), "log_key")
        self.assertEqual(log_tag_for_message("调用 ODA 转换 3 个 DXF -> DWG ..."), "log_key")
        self.assertEqual(log_tag_for_message("已连接后台 CAD：AutoCAD。"), "log_key")
        self.assertEqual(log_tag_for_message("-------- 依赖检查完成 --------"), "log_key")
        self.assertEqual(log_tag_for_message("  -> DWG 完成：D:\\Work\\NK6-07.dwg"), "log_key")
        self.assertEqual(
            log_tag_for_message(
                "  -> DXF 已生成：写出 14295 个；临时图框 7 个，尺寸符合 7 个，框套失败 0 个"
            ),
            "log_key",
        )

    def test_normal_progress_lines_stay_default(self) -> None:
        self.assertIsNone(log_tag_for_message("[1/1] 处理：NK6-07.jww"))
        self.assertIsNone(log_tag_for_message("  -> 已刷新 8 个图签属性的正中定位（等同属性编辑器确定）。"))


if __name__ == "__main__":
    unittest.main()
