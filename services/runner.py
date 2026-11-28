# 仿真调度：线程池负责提交和等结果，进程池负责真正的计算，进度通过共享队列传回来
import multiprocessing
import queue
import threading
import traceback
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

from db import q1
from services import sim as sim_svc
from services.common import BizError, param
from sim.worker import run_task, TaskCancelled


class SimRunner:
    def __init__(self):
        self.ppool = None
        self.tpool = None
        self.mgr = None
        self.queue = None
        self.cancel_flags = None
        self.progress = {}  # task_id -> (模拟到第几秒, 已疏散, 总人数)
        self.lock = threading.Lock()
        self.workers = 0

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

    def cancel(self, sid):
        st = sim_svc.cancel_task(sid)
        if st == "运行中" and self.cancel_flags is not None:
            self.cancel_flags[sid] = True

    def poll(self):
        """界面定时调用，把队列里的进度取出来"""
        if self.queue is None:
            return {}
        while True:
            try:
                tid, t, ev, total = self.queue.get_nowait()
            except queue.Empty:
                break
            except (EOFError, BrokenPipeError):
                break
            with self.lock:
                self.progress[tid] = (t, ev, total)
        with self.lock:
            return dict(self.progress)

    def shutdown(self):
        if self.ppool:
            self.ppool.shutdown(wait=False, cancel_futures=True)
        if self.tpool:
            self.tpool.shutdown(wait=False, cancel_futures=True)
        if self.mgr:
            self.mgr.shutdown()


runner = SimRunner()
