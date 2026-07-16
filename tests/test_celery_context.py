from celery import Task

from app.core.celery_app import job_id_var, task_postrun_handler, task_prerun_handler

# Mock functions representing different types of Celery tasks


def mock_normal_task(job_id, folder_path):
    pass


def mock_bound_task(self, job_id, folder_path):
    pass


def mock_chord_callback(results, job_id):
    pass


class MockTask(Task):
    def __init__(self, run_func, bind=False):
        self.run = run_func
        self.bind = bind
        self.name = run_func.__name__


def test_celery_context_normal_task():
    task = MockTask(mock_normal_task, bind=False)

    # Simulate celery passing args without self
    task_prerun_handler(task_id="1", task=task, args=("uuid-1", "/path"), kwargs={})
    assert job_id_var.get() == "uuid-1"

    task_postrun_handler(task_id="1", task=task)
    assert job_id_var.get() == "-"


def test_celery_context_bound_task():
    task = MockTask(mock_bound_task, bind=True)

    # Celery signal args cho bound task sẽ BỎ QUA tham số self
    # Nếu không parse cẩn thận, bind() sẽ map 'uuid-2' vào self, và '/path' vào job_id -> Sai bét!
    task_prerun_handler(task_id="2", task=task, args=("uuid-2", "/path"), kwargs={})
    assert job_id_var.get() == "uuid-2"

    task_postrun_handler(task_id="2", task=task)
    assert job_id_var.get() == "-"


def test_celery_context_chord_callback():
    task = MockTask(mock_chord_callback, bind=False)

    # Chord prepend results list vào đầu args, truyền job_id qua kwargs hoặc args tùy cách gọi
    # Gọi qua kwargs: finalize.s(job_id="uuid-3")
    task_prerun_handler(
        task_id="3", task=task, args=([{"status": "ok"}],), kwargs={"job_id": "uuid-3"}
    )
    assert job_id_var.get() == "uuid-3"

    task_postrun_handler(task_id="3", task=task)
    assert job_id_var.get() == "-"


def test_celery_context_bind_failure_fallback():
    # Giả lập task nội bộ của Celery (như celery.chord_unlock) không có job_id
    def internal_celery_task(request_id):
        pass

    task = MockTask(internal_celery_task, bind=False)

    # Sẽ nhảy vào try/except block và không ném lỗi
    task_prerun_handler(task_id="4", task=task, args=("req-123",), kwargs={})

    # Fallback mặc định là "-"
    assert job_id_var.get() == "-"

    task_postrun_handler(task_id="4", task=task)
    assert job_id_var.get() == "-"
