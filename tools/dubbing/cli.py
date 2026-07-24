"""
CLI конвейера: python -m tools.dubbing <команда> …
"""
import argparse
from pathlib import Path

from tools.dubbing.project import LANGS, STAGES, DubbingProject


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m tools.dubbing",
        description="Конвейер закадрового перевода видео (he/en → ru).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_extract = sub.add_parser("extract", help="Создать рабочую папку и извлечь звук")
    p_extract.add_argument("video", type=Path, help="Путь к видеофайлу")
    p_extract.add_argument("--lang", choices=LANGS, required=True, help="Язык оригинала")
    p_extract.add_argument(
        "--work-root", type=Path, default=Path("dubbing_work"),
        help="Корень рабочих папок (по умолчанию dubbing_work)",
    )

    p_tr = sub.add_parser("transcribe", help="Распознать речь и разделить спикеров")
    p_tr.add_argument("work_dir", type=Path, help="Рабочая папка видео")
    p_tr.add_argument("--speakers", type=int, default=None, help="Точное число спикеров, если известно")
    p_tr.add_argument("--cpu", action="store_true", help="Распознавать на процессоре")
    p_tr.add_argument("--no-diarize", action="store_true", help="Пропустить разделение спикеров")

    for name, help_text in [
        ("translate", "Черновой перевод DeepL (только английский)"),
        ("prompts", "Собрать пакеты для ChatGPT"),
        ("synth", "Озвучить финальный сценарий (edge-tts)"),
        ("assemble", "Собрать русскую дорожку и отчёт по таймингам"),
    ]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("work_dir", type=Path, help="Рабочая папка видео")

    sub.add_parser("serve", help="Сервер для браузерного расширения (127.0.0.1:8765)")

    p_status = sub.add_parser("status", help="Показать состояние этапов")
    p_status.add_argument("work_dir", type=Path, help="Рабочая папка видео")

    args = parser.parse_args(argv)

    if args.command == "extract":
        from tools.dubbing.extract import extract_audio

        project = DubbingProject.create(args.video, args.lang, args.work_root)
        extract_audio(project)
        print(f"Звук извлечён. Рабочая папка: {project.work_dir}")
        print("Следующий шаг: python -m tools.dubbing transcribe " + str(project.work_dir))
    elif args.command == "transcribe":
        from tools.dubbing.diarize import assign_speakers, diarize_audio
        from tools.dubbing.review import export_review, export_srt
        from tools.dubbing.transcribe import save_transcript, transcribe_audio

        project = DubbingProject.load(args.work_dir)
        segments = transcribe_audio(project, device="cpu" if args.cpu else "cuda")
        if not args.no_diarize:
            turns = diarize_audio(project, num_speakers=args.speakers)
            assign_speakers(segments, turns)
        save_transcript(project, segments)
        export_review(project, segments)
        export_srt(project, segments)
        project.mark_done("transcribe")
        print(f"Расшифровка готова: {len(segments)} сегментов.")
        print(f"Проверьте и поправьте: {project.transcript_review}")
        print(f"Для просмотра с видео: {project.work_dir / 'transcript.srt'}")
    elif args.command == "translate":
        from tools.dubbing.translate import translate_draft

        project = DubbingProject.load(args.work_dir)
        translate_draft(project)
        project.mark_done("translate")
        print("Следующий шаг: python -m tools.dubbing prompts " + str(project.work_dir))
    elif args.command == "prompts":
        project = DubbingProject.load(args.work_dir)
        from tools.dubbing.adapt import build_prompts

        n = build_prompts(project)
        project.mark_done("prompts")
        print(f"Готово {n} пакетов в {project.prompts_dir}.")
        print("Каждый chunk_NN.txt вставьте в ChatGPT, ответы сохраните подряд")
        print(f"в файл {project.script_final}")
    elif args.command == "synth":
        from tools.dubbing.synthesize import synthesize_script

        project = DubbingProject.load(args.work_dir)
        if not project.script_final.is_file():
            raise SystemExit(f"Нет файла {project.script_final} — сохраните ответ ChatGPT")
        synthesize_script(project)
        project.mark_done("synth")
        print("Следующий шаг: python -m tools.dubbing assemble " + str(project.work_dir))
    elif args.command == "assemble":
        from tools.dubbing.assemble import assemble_track

        project = DubbingProject.load(args.work_dir)
        assemble_track(project)
        print(f"Дорожка готова: {project.russian_track}")
        print(f"Проверьте отчёт: {project.timing_report}")
        print("Дальше — сведение в DaVinci Resolve (шаг 7 регламента).")
    elif args.command == "serve":
        from tools.dubbing.server import serve

        serve()
    elif args.command == "status":
        project = DubbingProject.load(args.work_dir)
        print(f"Видео: {project.video} (язык: {project.lang})")
        for stage in STAGES:
            mark = f"готов {project.done[stage]}" if project.is_done(stage) else "—"
            print(f"  {stage:<10} {mark}")


if __name__ == "__main__":
    main()
