"""纯 Python 二维码编码（app/qr_svg.py）回归测试。

矩阵固定样本与标准参考实现逐格核对过（纠错 M、字节模式、掩码 0），
这里锁住关键样本，避免后续调整布局/掩码/分块时悄悄产出扫不出来的二维码。
"""
import hashlib
import unittest
import xml.etree.ElementTree as ET

from app import qr_svg


HI_ROWS = [
    "111111100001101111111",
    "100000101111001000001",
    "101110100011101011101",
    "101110100101001011101",
    "101110101111101011101",
    "100000100101001000001",
    "111111101010101111111",
    "000000000010000000000",
    "101010100110100010010",
    "101100000011010101111",
    "000010111011011101111",
    "001011010101110111010",
    "110100101111011100100",
    "000000001000001000111",
    "111111100100100010011",
    "100000100110001000111",
    "101110101110101010101",
    "101110100111010101010",
    "101110101111011101101",
    "100000100111110111010",
    "111111101101011101111",
]

SAMPLE_DIRECT_URL = (
    "https://passport.aliyundrive.com/qrcodeCheck.htm"
    "?lgToken=135a066dfd07575b80e11530bc879d540_0000000&_from=havana"
)
SAMPLE_DIRECT_URL_HASH = "6238a48074f7fb425fb8400a3c857ef940ce2ceed1f457737a53d8bab78689cf"


class QrMatrixTest(unittest.TestCase):
    def test_hi_matrix_matches_fixed_reference(self):
        matrix = qr_svg.build_qr_matrix("hi")
        rows = ["".join("1" if cell else "0" for cell in row) for row in matrix]
        self.assertEqual(rows, HI_ROWS)

    def test_aliyun_qr_url_chooses_version_7_and_matches_hash(self):
        matrix = qr_svg.build_qr_matrix(SAMPLE_DIRECT_URL)
        self.assertEqual(len(matrix), 45)  # v7
        flattened = "".join("1" if cell else "0" for row in matrix for cell in row)
        self.assertEqual(hashlib.sha256(flattened.encode()).hexdigest(), SAMPLE_DIRECT_URL_HASH)

    def test_auto_version_grows_with_payload(self):
        cases = {1: "a", 14: "a" * 14, 15: "a" * 15, 26: "a" * 26, 27: "a" * 27,
                 63: "a" * 63, 107: "a" * 107, 180: "a" * 180, 213: "a" * 213}
        for length, text in cases.items():
            matrix = qr_svg.build_qr_matrix(text)
            size = len(matrix)
            self.assertEqual((size - 17) % 4, 0, f"长度 {length} 尺寸非法")
        self.assertEqual(len(qr_svg.build_qr_matrix("a" * 14)), 21)
        self.assertEqual(len(qr_svg.build_qr_matrix("a" * 15)), 25)
        self.assertEqual(len(qr_svg.build_qr_matrix("a" * 213)), 57)

    def test_rejects_empty_and_too_long(self):
        with self.assertRaises(ValueError):
            qr_svg.build_qr_matrix("")
        with self.assertRaises(ValueError):
            qr_svg.build_qr_matrix("x" * 214)

    def test_finder_patterns_present_at_three_corners(self):
        matrix = qr_svg.build_qr_matrix(SAMPLE_DIRECT_URL)
        n = len(matrix)
        for row0, col0 in ((0, 0), (0, n - 7), (n - 7, 0)):
            for r in range(7):
                for c in range(7):
                    edge = r in (0, 6) or c in (0, 6)
                    center = 2 <= r <= 4 and 2 <= c <= 4
                    self.assertEqual(matrix[row0 + r][col0 + c], edge or center)

    def test_svg_is_well_formed_and_sized(self):
        svg = qr_svg.build_qr_svg("hi")
        root = ET.fromstring(svg)
        self.assertTrue(root.tag.endswith("svg"))
        self.assertEqual(root.attrib["viewBox"], "0 0 29 29")
        self.assertIn("<path", svg)
        self.assertIn('fill="#000000"', svg)
        self.assertIn('fill="#ffffff"', svg)
        # 边框参数生效：0 边框时 viewBox 等于矩阵尺寸
        svg0 = qr_svg.build_qr_svg("hi", border=0)
        self.assertIn('viewBox="0 0 21 21"', svg0)


if __name__ == "__main__":
    unittest.main()
