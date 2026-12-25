//! 开发验证协议。只接受导出脚本的 BEN3 单图模型和本地 RGB8 PNG。
use crate::image::{read_image, restore, save_alpha, SIDE};
use ort::{
    ep::{cuda::ConvAlgorithmSearch, ArenaExtendStrategy, CUDA},
    session::Session,
    value::Tensor,
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::fs::{self, File};
use std::io::{self, BufRead, BufWriter, Write};
use std::path::{Path, PathBuf};
use std::time::Instant;

pub type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

#[derive(Deserialize)]
#[serde(tag = "cmd", rename_all = "lowercase", deny_unknown_fields)]
enum Request {
    Ping,
    Shutdown,
    Infer {
        input: PathBuf,
        output: PathBuf,
        hypothesis: Option<usize>,
        // 单独对照计算图时使用同一份已归一化输入。默认走原始 PNG 全流程。
        tensor: Option<PathBuf>,
        #[serde(default)]
        dump: bool,
    },
}

fn save_floats(path: &Path, data: &[f32]) -> Result<()> {
    let mut out = BufWriter::new(File::create_new(path)?);
    for x in data {
        out.write_all(&x.to_le_bytes())?;
    }
    out.flush()?;
    Ok(())
}

fn read_tensor(path: &Path) -> Result<Vec<f32>> {
    let len = (3 * SIDE * SIDE * 4) as u64;
    if fs::metadata(path)?.len() != len {
        return Err("输入张量大小错误".into());
    }
    let bytes = fs::read(path)?;
    let data = bytes
        .chunks_exact(4)
        .map(|x| f32::from_le_bytes(x.try_into().unwrap()))
        .collect::<Vec<_>>();
    if bytes.len() as u64 != len || data.iter().any(|v| !v.is_finite()) {
        return Err("无效输入张量".into());
    }
    Ok(data)
}

fn choice(scores: &[f32], manual: Option<usize>) -> Result<usize> {
    if scores.len() != 3 || scores.iter().any(|x| !x.is_finite()) {
        return Err("候选评分无效".into());
    }
    let best = (1..3).fold(0, |i, j| if scores[j] > scores[i] { j } else { i });
    match manual {
        Some(i @ 0..=2) => Ok(i),
        Some(_) => Err("候选索引仅支持 0、1、2".into()),
        None => Ok(best),
    }
}

fn handle(session: &mut Session, request: Request) -> Result<Value> {
    let Request::Infer {
        input,
        output,
        hypothesis,
        tensor,
        dump,
    } = request
    else {
        return Ok(json!({"ok":true,"event":"pong"}));
    };
    if output.exists() || input == output {
        return Err("输出文件已存在".into());
    }
    if hypothesis.is_some_and(|i| i > 2) {
        return Err("候选索引仅支持 0、1、2".into());
    }
    let start = Instant::now();
    let (w, h, mut data) = read_image(&input, tensor.is_none())?;
    if let Some(path) = tensor {
        data = read_tensor(&path)?;
    }
    if dump {
        save_floats(&output.with_extension("input.f32"), &data)?;
    }
    let x = Tensor::from_array(([1, 3, SIDE, SIDE], data))?;
    let prepared = Instant::now();
    let out = session.run(ort::inputs!["input" => x])?;
    let (dims, masks) = out.get("masks").ok_or("缺少蒙版")?.try_extract_tensor::<f32>()?;
    let (sd, scores) = out.get("scores").ok_or("缺少评分")?.try_extract_tensor::<f32>()?;
    let inferred = Instant::now();
    if **dims != [1, 3, SIDE as i64, SIDE as i64]
        || **sd != [1, 3]
        || masks.iter().any(|x| !(0.0..=1.0).contains(x))
    {
        return Err("BEN3 输出尺寸或概率无效".into());
    }
    let selected = choice(scores, hypothesis)?;
    let offset = selected * SIDE * SIDE;
    let alpha = restore(&masks[offset..offset + SIDE * SIDE], w, h);
    if dump {
        save_floats(&output.with_extension("masks.f32"), masks)?;
        save_floats(&output.with_extension("scores.f32"), scores)?;
    }
    save_alpha(&output, w, h, &alpha)?;
    Ok(
        json!({"ok":true, "size":[w,h], "choice":selected, "scores":scores,
        "prepare_s":(prepared-start).as_secs_f64(), "infer_s":(inferred-prepared).as_secs_f64(),
        "total_s":start.elapsed().as_secs_f64()}),
    )
}

fn send(reply: Value) -> Result<()> {
    let mut out = io::stdout().lock();
    writeln!(out, "{reply}")?;
    out.flush()?;
    Ok(())
}

pub fn serve() -> Result<()> {
    let start = Instant::now();
    let mut args: Vec<_> = std::env::args_os().skip(1).collect();
    let tf32 = args.last().is_some_and(|v| v == "--allow-tf32");
    if tf32 {
        args.pop();
    }
    let [lib, graph, target] = args.as_slice() else {
        return Err("pixelflow-inference <onnxruntime.dll> <ben3.onnx> <cpu|cuda> [--allow-tf32]".into());
    };
    let device = target.to_str().ok_or("推理设备无效")?;
    let lib = Path::new(lib);
    if !lib.is_absolute() || !lib.is_file() {
        return Err("请指定本地 ONNX Runtime 库的绝对路径".into());
    }
    ort::init_from(lib)?.with_telemetry(false).commit();
    // 按实际需要扩展计算缓冲，避免第二次推理又为内存布局预留整块空间。
    let mut builder = Session::builder()?
        .with_intra_threads(8)?
        .with_memory_pattern(false)?;
    match device {
        "cuda" => {
            let cuda = CUDA::default()
                .with_device_id(0)
                .with_tf32(tf32)
                .with_arena_extend_strategy(ArenaExtendStrategy::SameAsRequested)
                .with_conv_algorithm_search(ConvAlgorithmSearch::Heuristic);
            builder = builder.with_execution_providers([cuda.build().error_on_failure()])?;
        }
        "cpu" if !tf32 => {}
        "cpu" => return Err("TF32 选项只适用于 CUDA".into()),
        _ => return Err("推理设备仅支持 cpu 或 cuda".into()),
    }
    let mut session = builder.commit_from_file(graph)?;
    if session.inputs().len() != 1
        || session.inputs()[0].name() != "input"
        || session
            .outputs()
            .iter()
            .map(|out| out.name())
            .ne(["masks", "scores"])
    {
        return Err("需要 BEN3 单图三候选网络".into());
    }
    send(
        json!({"ok":true,"event":"ready","device":device,"tf32":tf32,"session_s":start.elapsed().as_secs_f64()}),
    )?;
    for line in io::stdin().lock().lines() {
        let request = serde_json::from_str(&line?);
        if matches!(request, Ok(Request::Shutdown)) {
            drop(session);
            return send(json!({"ok":true,"event":"bye"}));
        }
        let result = request
            .map_err(Into::into)
            .and_then(|req| handle(&mut session, req));
        send(result.unwrap_or_else(|err| json!({"ok":false,"error":err.to_string()})))?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn ties_and_override() {
        assert_eq!(choice(&[0., 1., 1.], None).unwrap(), 1);
        assert_eq!(choice(&[0., 1., 1.], Some(0)).unwrap(), 0);
        assert!(choice(&[0.; 3], Some(3)).is_err());
        assert!(choice(&[0., f32::NAN, 1.], None).is_err());
    }
}
