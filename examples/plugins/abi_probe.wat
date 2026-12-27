;; Минимальный пример ABI Steam Cart Manager без импортов и доступа к ОС.
(module
  (memory (export "memory") 1)
  (data (i32.const 0) "{\22abi\22:\22ok\22}")
  (func (export "alloc") (param $size i32) (result i32)
    i32.const 1024)
  (func (export "handle") (param $ptr i32) (param $size i32) (result i64)
    local.get $size
    i32.eqz
    if unreachable end
    local.get $ptr
    i32.load8_u
    i32.const 123
    i32.ne
    if unreachable end
    ;; Адрес 0 в старших 32 битах, длина 12 в младших.
    i64.const 12))
