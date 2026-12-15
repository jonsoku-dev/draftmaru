"""Check bounded live change and recovery safety, negative controls and the optional pure proof."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

TLC_SHA256 = '936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88'
SUCCESS = 'Model checking completed. No error has been found.'


def run(command, directory):
    result = subprocess.run(command, cwd=directory, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, check=False)
    print(result.stdout, end='', flush=True)
    return result


def check(tlc, scratch, model, config, invariant=None):
    print(f'Checking {model} with {config}', flush=True)
    result = run([*tlc, '-config', config, model], scratch)
    code, outcome = (12, f'Invariant {invariant} is violated.') if invariant else (0, SUCCESS)
    if result.returncode != code or outcome not in result.stdout:
        raise SystemExit(f'{config} did not produce the expected TLC result')


def check_guards(tlc, source, scratch, model, config, guards):
    shutil.copyfile(source / model, scratch / model)
    settings = (source / config).read_text()
    (scratch / config).write_text(settings)
    check(tlc, scratch, model, config)
    for guard, invariant in guards:
        enabled = f'{guard} = TRUE'
        if settings.count(enabled) != 1:
            raise SystemExit(f'{config} must enable {guard} exactly once')
        mutant = f'{guard}.cfg'
        (scratch / mutant).write_text(settings.replace(enabled, f'{guard} = FALSE'))
        check(tlc, scratch, model, mutant, invariant)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jar', type=Path, required=True, help='Official TLA+ Tools v1.7.4 JAR')
    parser.add_argument('--java', default='java')
    parser.add_argument('--lean', help='Path to Lean 4.36.0 for the pure digest proof')
    args = parser.parse_args()
    if hashlib.sha256(args.jar.read_bytes()).hexdigest() != TLC_SHA256:
        parser.error('TLC JAR hash does not match TLA+ Tools v1.7.4')
    source = Path(__file__).resolve().parent
    tlc = [args.java, '-XX:+UseParallelGC', '-cp', str(args.jar.resolve()),
           'tlc2.TLC', '-workers', '1', '-deadlock']
    with tempfile.TemporaryDirectory(prefix='figma-flow-live-verification-') as directory:
        scratch = Path(directory)
        model = 'ReverseSyncRecovery.tla'
        shutil.copyfile(source / model, scratch / model)
        for config, invariant in (
            ('legacy-recovery.cfg', 'NoStaleRecoveryStart'),
            ('unguarded-swap.cfg', 'NoRecoveryOverwrite'),
            ('recovery.cfg', None),
        ):
            shutil.copyfile(source / config, scratch / config)
            check(tlc, scratch, model, config, invariant)
        check_guards(tlc, source, scratch, 'LiveChangeFence.tla', 'live-fence.cfg', (
            ('CheckStableRead', 'StableSample'),
            ('CheckClaimScope', 'ScopeMatchesClaim'),
            ('CheckCurrentBatch', 'CurrentBatchAtApply'),
            ('CheckSourceCursor', 'MatchingSourceAtApply'),
        ))
        check_guards(tlc, source, scratch, 'AcceptedReportRecovery.tla', 'report-recovery.cfg', (
            ('CheckAcceptanceBeforeWeb', 'AcceptanceBeforeOriginalWeb'),
            ('CheckAcceptance', 'OnlyAcceptedReport'),
            ('CheckRecoveryReport', 'CheckedReportBeforeRecoveryWeb'),
            ('CheckReportPreimage', 'KeepChangedReport'),
            ('CheckVerifiedWeb', 'VerifiedBeforePromotion'),
            ('SkipIdenticalReport', 'IdempotentPromotion'),
        ))
        if args.lean:
            version = run([args.lean, '--version'], scratch)
            if version.returncode or 'version 4.36.0' not in version.stdout:
                raise SystemExit('The digest proof uses Lean 4.36.0')
            proof = scratch / 'RecoveryRule.lean'
            shutil.copyfile(source / proof.name, proof)
            result = run([args.lean, '-DwarningAsError=true', proof.name], scratch)
            theorems = ('staleGraphPreserved', 'unknownWebPreserved', 'recoveryIsIdempotent')
            if result.returncode or any(
                f"'{theorem}' does not depend on any axioms" not in result.stdout for theorem in theorems
            ):
                raise SystemExit('The digest proof did not establish all three theorems without axioms')


if __name__ == '__main__':
    main()
