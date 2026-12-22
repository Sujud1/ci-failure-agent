from tasks.worker import Worker


def test_job_result():
    w = Worker()
    job = w.submit(lambda: 6 * 7)
    assert job.wait(timeout=5)
    assert job.result == 42


def test_job_with_args():
    w = Worker()
    job = w.submit(pow, 2, 10)
    assert job.wait(timeout=5)
    assert job.result == 1024


def test_jobs_in_order():
    w = Worker()
    jobs = [w.submit(lambda i=i: i) for i in range(3)]
    assert all(j.wait(timeout=5) for j in jobs)
    assert [j.result for j in jobs] == [0, 1, 2]
