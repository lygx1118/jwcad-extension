//! Mainland Jw_cad stores ANSI CStrings as GBK/GB18030 (Windows 936),
//! not Japanese CP932.

use encoding_rs::GB18030;

/// Decode an ANSI payload as Simplified Chinese. Does not sniff UTF-8/UTF-16 BOMs.
pub fn decode_ansi_simplified_chinese(bytes: &[u8]) -> (String, bool) {
    let (decoded, had_errors) = GB18030.decode_without_bom_handling(bytes);
    (decoded.trim_end_matches('\0').to_string(), had_errors)
}
