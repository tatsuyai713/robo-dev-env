"""Check the application-facing Zenoh TCP connection against an isolated Jazzy router."""
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import rclpy
from std_msgs.msg import String
from robot.s1.wifi.client import Transport


class Pipe:
    def __init__(self, proc):
        self.proc=proc
    def sendall(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()
    def recv(self, size):
        return self.proc.stdout.read1(size)


def main(folder):
    rclpy.init()
    node=rclpy.create_node('s1_topic_test')
    received=[]
    pub=node.create_publisher(String,'sdk/raw',10)
    node.create_subscription(String,'user/hello',lambda m: received.append(m.data),10)
    done=threading.Event()
    errors=[]
    with subprocess.Popen([folder/'link'],stdin=subprocess.PIPE,stdout=subprocess.PIPE) as link:
        endpoint=link.stdout.readline().decode().strip()
        assert endpoint.startswith('tcp/127.0.0.1:')
        def forward():
            try:
                Transport(Pipe(link)).relay_topics(done)
            except Exception as e:
                errors.append(e)
        thread=threading.Thread(target=forward,daemon=True)
        thread.start()
        app=subprocess.Popen([folder/'my_app'],env=dict(os.environ,ZENOH_CONNECT=endpoint),
                             stdin=subprocess.DEVNULL,close_fds=True)
        try:
            end=time.monotonic()+6
            while time.monotonic()<end and not errors:
                rclpy.spin_once(node,timeout_sec=.05)
                if node.count_subscribers('sdk/raw') and node.count_publishers('user/hello'):
                    break
            assert 's1_app' in node.get_node_names(),errors
            assert node.count_subscribers('sdk/raw')==node.count_publishers('user/hello')==1
            for i in range(3):
                pub.publish(String(data=str(i)))
                rclpy.spin_once(node,timeout_sec=.1)
            end=time.monotonic()+5
            while time.monotonic()<end and len(received)<3:
                rclpy.spin_once(node,timeout_sec=.1)
            assert received==['Hello from RoboMaster S1!']*3,(received,errors)
            assert app.wait(timeout=4)==0
            assert not errors,errors
            print('PASS /sdk/raw -> Zenoh -> /s1_app -> /user/hello (3/3)')
        finally:
            done.set()
            if app.poll() is None:
                app.terminate()
                app.wait()
            thread.join(4)
            link.stdin.close()
            node.destroy_node()
            rclpy.try_shutdown()


if __name__=='__main__':
    main(Path(sys.argv[1]))
