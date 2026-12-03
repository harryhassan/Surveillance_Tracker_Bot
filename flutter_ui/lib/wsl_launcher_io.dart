import 'dart:convert';
import 'dart:io';

class WslLauncher {
  Process? _proc;

  bool get isSupported => Platform.isWindows;
  bool get isRunning => _proc != null;

  static String get _wslDistro {
    final env = Platform.environment['SURVEILLANCE_WSL_DISTRO'];
    return (env != null && env.trim().isNotEmpty) ? env.trim() : 'Ubuntu-24.04';
  }

  static String _resolveRosWsWin() {
    final override = Platform.environment['SURVEILLANCE_ROS_WS'];
    if (override != null &&
        override.trim().isNotEmpty &&
        Directory(override.trim()).existsSync()) {
      return override.trim();
    }

    final candidates = <Directory>[
      File(Platform.resolvedExecutable).parent,
      Directory.current,
    ];

    for (final start in candidates) {
      var dir = start;
      for (var i = 0; i < 6; i++) {
        final direct = Directory('${dir.path}${Platform.pathSeparator}ros2_ws');
        if (direct.existsSync()) return direct.path;
        if (dir.path.endsWith('${Platform.pathSeparator}ros2_ws')) {
          return dir.path;
        }
        final parent = dir.parent;
        if (parent.path == dir.path) break;
        dir = parent;
      }
    }
    return '${Directory.current.path}${Platform.pathSeparator}ros2_ws';
  }

  Future<String> startMode(String mode, {void Function(String)? onLog}) async {
    if (!Platform.isWindows) return 'Unsupported platform';
    await stopAll();

    final String bashCmd;
    if (mode == 'auto') {
      bashCmd =
          "sed -i 's/\\r\$//' scripts/run_auto_mode.sh && bash scripts/run_auto_mode.sh hybrid";
    } else {
      bashCmd =
          'export GALLIUM_DRIVER=d3d12 && export MESA_D3D12_DEFAULT_ADAPTER_NAME=NVIDIA && '
          'export ROS_DOMAIN_ID=30 && export TURTLEBOT3_MODEL=waffle && '
          'source /opt/ros/jazzy/setup.bash && source install/setup.bash && '
          'ros2 launch surveillance_sim surveillance_world.launch.py '
          'bridge_clock:=true robot:=true localization:=true nav:=true rosbridge:=true yolo:=true rviz:=true';
    }

    final rosWsWin = _resolveRosWsWin();
    final distro = _wslDistro;

    _proc = await Process.start(
      'wsl',
      ['-d', distro, '--cd', rosWsWin, 'bash', '-lc', bashCmd],
    );

    _proc!.stdout.transform(utf8.decoder).listen((chunk) {
      if (onLog != null) onLog(chunk);
    });
    _proc!.stderr.transform(utf8.decoder).listen((chunk) {
      if (onLog != null) onLog(chunk);
    });
    _proc!.exitCode.then((code) {
      if (onLog != null) onLog('\n[WSL exited with code $code]\n');
      _proc = null;
    });

    return 'Started WSL ($mode) stack...';
  }

  Future<String> stopAll() async {
    if (_proc != null) {
      _proc!.kill(ProcessSignal.sigint);
      _proc = null;
    }
    if (Platform.isWindows) {
      await Process.run('wsl', [
        '-d',
        _wslDistro,
        'bash',
        '-lc',
        'pkill -INT -f auto_map_manager 2>/dev/null || true; '
            'pkill -INT -f ros2 2>/dev/null || true; '
            'pkill -INT ruby 2>/dev/null || true',
      ]);
    }
    return 'Stopped WSL ROS processes.';
  }
}
