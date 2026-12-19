class Taskshift < Formula
  desc "Choose coding models locally for Codex, Claude Code and Ollama"
  homepage "https://github.com/rinnegannn/taskshift"
  url "https://github.com/rinnegannn/taskshift.git", tag: "v0.2.0"
  license "MIT"

  depends_on "python@3.14"

  def install
    inreplace "taskshift.py", "#!/usr/bin/env python3", "#!#{Formula["python@3.14"].opt_bin}/python3.14"
    bin.install "taskshift.py" => "taskshift"
  end

  test do
    assert_match "fast", shell_output("#{bin}/taskshift -n 'Fix typo'")
  end
end
