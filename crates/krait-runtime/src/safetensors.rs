use crate::mmap::{MappedFile, MappedSlice};
use crate::MapError;
use std::path::Path;

#[derive(Debug)]
pub struct TensorView {
    pub name: String,
    pub dtype: String,
    pub shape: Vec<usize>,
    pub start: usize,
    pub len: usize,
}

pub struct SafeTensorFile {
    mapped: MappedFile,
    pub tensors: Vec<TensorView>,
    pub mapped_len: usize,
    data_off: usize,
}

pub fn load_safetensors(path: &Path) -> Result<SafeTensorFile, MapError> {
    let mapped = MappedFile::open_read_only(path)?;
    if mapped.len() < 8 {
        return Err(MapError::Io("truncated safetensors header".into()));
    }
    let prefix = mapped.copy_range(0, 8)?;
    let header_len = u64::from_le_bytes(prefix[0..8].try_into().unwrap()) as usize;
    if 8 + header_len > mapped.len() {
        return Err(MapError::Io("safetensors header overruns file".into()));
    }
    let header_bytes = mapped.copy_range(8, header_len)?;
    let header = std::str::from_utf8(&header_bytes).map_err(|e| MapError::Io(e.to_string()))?;
    let data_off = 8 + header_len;
    let data_len = mapped.len().saturating_sub(data_off);
    let tensors = parse_header(header, data_len)?;
    Ok(SafeTensorFile {
        mapped_len: mapped.len(),
        mapped,
        tensors,
        data_off,
    })
}

impl SafeTensorFile {
    pub fn tensor_slice(&self, name: &str) -> Result<MappedSlice<'_, u8>, MapError> {
        let t = self
            .tensors
            .iter()
            .find(|t| t.name == name)
            .ok_or(MapError::Bounds)?;
        self.mapped.slice(self.data_off + t.start, t.len)
    }
}

pub fn parse_safetensors(raw: &[u8]) -> Result<SafeTensorFile, MapError> {
    if raw.len() < 8 {
        return Err(MapError::Io("truncated safetensors header".into()));
    }
    let header_len = u64::from_le_bytes(raw[0..8].try_into().unwrap()) as usize;
    if 8 + header_len > raw.len() {
        return Err(MapError::Io("safetensors header overruns file".into()));
    }
    let header = std::str::from_utf8(&raw[8..8 + header_len]).map_err(|e| MapError::Io(e.to_string()))?;
    let data_off = 8 + header_len;
    let tensors = parse_header(header, raw.len().saturating_sub(data_off))?;
    let mapped = MappedFile::sealed_copy(raw)?;
    Ok(SafeTensorFile {
        mapped_len: raw.len(),
        mapped,
        tensors,
        data_off,
    })
}

fn parse_header(header: &str, data_len: usize) -> Result<Vec<TensorView>, MapError> {
    let mut tensors = Vec::new();
    for entry in split_entries(header) {
        let name = entry
            .split(':')
            .next()
            .unwrap_or("t")
            .trim()
            .trim_matches('"')
            .to_string();
        if name == "__metadata__" {
            continue;
        }
        let dtype = extract_str(&entry, "dtype").unwrap_or_else(|| "BF16".into());
        let shape = extract_shape(&entry);
        let (start, end) = extract_offsets(&entry).unwrap_or((0, data_len));
        if end > data_len || start > end {
            return Err(MapError::Bounds);
        }
        let expect = shape.iter().product::<usize>() * dtype_size(&dtype);
        if expect != 0 && end - start != expect {
            return Err(MapError::Io(format!(
                "shape/dtype contract mismatch for {name}: shape {shape:?} dtype {dtype} bytes {}",
                end - start
            )));
        }
        tensors.push(TensorView {
            name,
            dtype,
            shape,
            start,
            len: end - start,
        });
    }
    Ok(tensors)
}

fn dtype_size(dtype: &str) -> usize {
    match dtype {
        "BF16" | "F16" => 2,
        "F32" | "I32" => 4,
        "F64" | "I64" => 8,
        "F8_E4M3" | "F8_E5M2" | "I8" | "U8" => 1,
        _ => 0,
    }
}

fn split_entries(header: &str) -> Vec<String> {
    let inner = header.trim().trim_start_matches('{').trim_end_matches('}');
    let mut out = Vec::new();
    let mut depth = 0i32;
    let mut cur = String::new();
    for c in inner.chars() {
        if c == '{' {
            depth += 1;
        } else if c == '}' {
            depth -= 1;
        }
        if c == ',' && depth == 0 {
            if !cur.trim().is_empty() {
                out.push(cur.trim().to_string());
            }
            cur.clear();
        } else {
            cur.push(c);
        }
    }
    if !cur.trim().is_empty() {
        out.push(cur.trim().to_string());
    }
    out
}

fn extract_str(part: &str, key: &str) -> Option<String> {
    let pat = format!("\"{key}\":\"");
    let i = part.find(&pat)? + pat.len();
    let rest = &part[i..];
    let end = rest.find('"')?;
    Some(rest[..end].to_string())
}

fn extract_shape(part: &str) -> Vec<usize> {
    let Some(i) = part.find("\"shape\":[") else {
        return vec![];
    };
    let rest = &part[i + 9..];
    let end = rest.find(']').unwrap_or(0);
    rest[..end]
        .split(',')
        .filter_map(|s| s.trim().parse().ok())
        .collect()
}

fn extract_offsets(part: &str) -> Option<(usize, usize)> {
    let i = part.find("\"data_offsets\":[")? + 16;
    let rest = &part[i..];
    let end = rest.find(']')?;
    let mut it = rest[..end].split(',');
    let a = it.next()?.trim().parse().ok()?;
    let b = it.next()?.trim().parse().ok()?;
    Some((a, b))
}
