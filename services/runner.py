# 仿真调度：线程池负责提交和等结果，进程池负责真正的计算，进度通过共享队列传回来
# SimRunner 是单例：整个程序只能有一个进程池，不然每个页面各建一个，CPU 会被占满
# 进度和“任务结束”用观察者模式通知界面：界面实现 SimListener 的方法，再 add_listener 订阅
import multiprocessing
import queue
import threading
import traceback
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

from db import q1
from services import sim as sim_svc
from services.common import BizError, param
from sim.worker import run_task, TaskCancelled


class SimListener:
    """观察者接口。方法都在界面线程里被调用，可以直接改控件"""

    def on_progress(self, sid, t, evacuated, total):
        pass

    def on_finished(self, sid, status):
        pass


class SimRunner:
    _instance = None
    _ilock = threading.Lock()

    def __new__(cls):
        with cls._ilock:
            if cls._instance is None:
                obj = super().__new__(cls)
                obj._ready = False
                cls._instance = obj
        return cls._instance

    def __init__(self):
        if self._ready:
            return
        self._ready = True
        self.ppool = None
        self.tpool = None
        self.mgr = None
        self.queue = None          # 子进程 -> 主进程的进度（跨进程的共享队列）
        self.cancel_flags = None
        self.events = queue.Queue()  # 线程 -> 界面线程的“任务结束”事件
        self.progress = {}         # task_id -> (模拟到第几秒, 已疏散, 总人数)
        self.listeners = []
        self.lock = threading.Lock()
        self.workers = 0

    @classmethod
    def instance(cls):
        return cls()

    # ---------- 观察者 ----------
    def add_listener(self, obj):
        if obj not in self.listeners:
            self.listeners.append(obj)

    def remove_listener(self, obj):
        if obj in self.listeners:
            self.listeners.remove(obj)

    def _notify(self, method, *args):
        for obj in list(self.listeners):
            try:
                getattr(obj, method)(*args)
            except Exception:
                traceback.print_exc()

    # ---------- 进程池 ----------
    def _ensure(self):
        n = max(1, int(param("sim_workers")))
        if self.ppool is not None and n == self.workers:
            return
        if self.ppool is not None:
            self.ppool.shutdown(wait=False, cancel_futures=True)
            self.tpool.shutdown(wait=False, cancel_futures=True)
        if self.mgr is None:
            self.mgr = multiprocessing.Manager()
            self.queue = self.mgr.Queue()
            self.cancel_flags = self.mgr.dict()
        self.ppool = ProcessPoolExecutor(max_workers=n)
        # 线程数和进程数一样，一个线程盯一个进程，多出来的任务在线程池里排队
        self.tpool = ThreadPoolExecutor(max_workers=n)
        self.workers = n

    def submit(self, sim_ids):
        self._ensure()
        for sid in sim_ids:
            self.tpool.submit(self._run_one, sid)

    def _run_one(self, sid):
        s = q1("SELECT status FROM simulation WHERE id=?", (sid,))
        if not s or s["status"] != "排队中":
            return  # 排队时被取消了
        try:
            try:
                task = sim_svc.build_task(sid)
                sim_svc.set_running(sid)
            except Exception as e:
                sim_svc.set_failed(sid, f"准备数据出错：{e}")
                return
            fut = self.ppool.submit(run_task, task, self.queue, self.cancel_flags)
            try:
                res = fut.result()
                sim_svc.save_result(sid, res)
            except TaskCancelled:
                sim_svc.set_cancelled(sid)
            except TimeoutError as e:
                sim_svc.set_failed(sid, str(e), timeout=True)
            except BizError as e:
                sim_svc.set_failed(sid, str(e))
            except Exception as e:
                traceback.print_exc()
                sim_svc.set_failed(sid, f"{type(e).__name__}: {e}")
        finally:
            with self.lock:
                self.progress.pop(sid, None)
            row = q1("SELECT status FROM simulation WHERE id=?", (sid,))
            self.events.put((sid, row["status"] if row else ""))

    def cancel(self, sid):
        st = sim_svc.cancel_task(sid)
        if st == "运行中" and self.cancel_flags is not None:
            self.cancel_flags[sid] = True
        elif st == "排队中":
            self.events.put((sid, "已取消"))

    def poll(self):
        """界面定时调用：把两个队列里的消息取出来，通知订阅者"""
        if self.queue is not None:
            while True:
                try:
                    tid, t, ev, total = self.queue.get_nowait()
                except queue.Empty:
                    break
                except (EOFError, BrokenPipeError):
                    break
                with self.lock:
                    self.progress[tid] = (t, ev, total)
                self._notify("on_progress", tid, t, ev, total)
        while True:
            try:
                sid, status = self.events.get_nowait()
            except queue.Empty:
                break
            self._notify("on_finished", sid, status)
        with self.lock:
            return dict(self.progress)

    def shutdown(self):
        if self.ppool:
            self.ppool.shutdown(wait=False, cancel_futures=True)
        if self.tpool:
            self.tpool.shutdown(wait=False, cancel_futures=True)
        if self.mgr:
            self.mgr.shutdown()
        self.ppool = self.tpool = self.mgr = self.queue = None
        self.workers = 0


runner = SimRunner()
