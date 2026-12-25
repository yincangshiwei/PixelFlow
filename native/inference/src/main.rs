//! 单张 BEN3 运行时验证程序。
mod ben3;
mod image;

fn main() {
    if let Err(error) = ben3::serve() {
        eprintln!("{error}");
        std::process::exit(1);
    }
}
