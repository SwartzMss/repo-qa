# 源码取证方法

## 用固定提交查询

将下面的占位符替换成实际路径和引用。始终用解析出的提交 SHA 做搜索和行号核对，即使工作树有未提交修改。

```bash
git --no-replace-objects -C "<REPO>" rev-parse --verify --end-of-options "<REF>^{commit}"
git --no-replace-objects -C "<REPO>" ls-tree -r --name-only "<SHA>"
git --no-replace-objects -C "<REPO>" grep -n -F -e "<SYMBOL_OR_KEY>" "<SHA>" --
git --no-replace-objects -C "<REPO>" show "<SHA>:<PATH>"
git --no-replace-objects --literal-pathspecs -C "<REPO>" grep -n -e "^" "<SHA>" -- "<PATH>"
```

最后一条按 Git 文件内容输出行号，适合核对引用。Git grep 返回 1 代表未匹配，可换同义名、日志文本、别名或注册点。离线读取部分克隆时，在 Git 进程环境设置 `GIT_NO_LAZY_FETCH=1`，缺对象就说明当前版本无法完整核对。使用只读连接器时，在同一提交上定位同样的文件和行号。

## 追踪调用链

1. 找入口或事件注册，例如命令入口、服务初始化、IPC 路由、回调绑定。
2. 读入口函数体并追踪相关的被调用方。再反向找调用点，确认参数、执行条件、错误回传和对象生命周期。
3. C/C++ 中区分声明、实际链接的定义与测试替身。查到多份定义时，结合 CMake、Make、Android.bp、CI 目标或项目现有的宏配置判断哪些目标使用哪份实现。遇到虚函数或函数指针，沿构造、注入或注册点定位实际绑定。只有头文件引用时，按依赖线索继续查。
4. 结论与证据相邻。复杂链路可逐跳列出路径和行号。只看到注册接口或遇到仓库外实现时，说明链路确认到哪一步。

例如「休眠时 MQTT 重连会继续吗」，先定位休眠入口和重连任务的注册位置，再核对休眠分支是否取消任务、回调是否可能在取消后继续，以及唤醒后如何恢复。存在产品宏时按变体列出结论。引用只使用当前仓库核对过的真实文件与行号。
