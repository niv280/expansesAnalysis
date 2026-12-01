#!/usr/bin/env python3
"""
Merge Missing Transactions Script
Safely adds missing transactions from fresh scrape to existing data
Creates backup before any modifications
"""

import os
import pandas as pd
import glob
import shutil
from datetime import datetime

def merge_account_data(existing_file, fresh_file, account_name, dry_run=True):
    """
    Merge missing transactions from fresh scrape into existing data
    """
    try:
        existing_df = pd.read_csv(existing_file, comment='#')
        fresh_df = pd.read_csv(fresh_file, comment='#')
    except FileNotFoundError as e:
        return {'error': str(e)}
    
    if 'identifier' not in existing_df.columns or 'identifier' not in fresh_df.columns:
        return {'error': 'Missing identifier column'}
    
    # Find missing transactions
    existing_ids = set(existing_df['identifier'].values)
    fresh_ids = set(fresh_df['identifier'].values)
    missing_ids = fresh_ids - existing_ids
    
    if len(missing_ids) == 0:
        return {
            'account': account_name,
            'existing_count': len(existing_df),
            'added_count': 0,
            'new_total': len(existing_df),
            'status': 'no_changes'
        }
    
    # Get missing transactions
    missing_txns = fresh_df[fresh_df['identifier'].isin(missing_ids)].copy()
    
    # Merge and sort by date
    merged_df = pd.concat([existing_df, missing_txns], ignore_index=True)
    if 'date' in merged_df.columns:
        merged_df['date'] = pd.to_datetime(merged_df['date'])
        merged_df = merged_df.sort_values('date')
    
    result = {
        'account': account_name,
        'existing_count': len(existing_df),
        'added_count': len(missing_txns),
        'new_total': len(merged_df),
        'status': 'merged'
    }
    
    if not dry_run:
        # Save merged data
        merged_df.to_csv(existing_file, index=False)
        result['status'] = 'saved'
    
    return result

def merge_directories(existing_dir='./data', fresh_dir='./data_full_test', dry_run=True):
    """
    Merge missing transactions from fresh directory into existing directory
    """
    mode = "DRY RUN" if dry_run else "ACTUAL MERGE"
    
    print("\n" + "="*80)
    print(f"MERGE MISSING TRANSACTIONS - {mode}")
    print("="*80)
    print(f"Existing Data: {existing_dir}")
    print(f"Fresh Scrape:  {fresh_dir}")
    print(f"Mode:          {mode}")
    print(f"Date:          {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("="*80 + "\n")
    
    if not os.path.exists(existing_dir):
        print(f"❌ Error: Directory '{existing_dir}' does not exist!")
        return
    
    if not os.path.exists(fresh_dir):
        print(f"❌ Error: Directory '{fresh_dir}' does not exist!")
        return
    
    # Create backup before actual merge
    if not dry_run:
        backup_dir = f'{existing_dir}.backup_{datetime.now().strftime("%Y%m%d_%H%M%S")}'
        print(f"📦 Creating backup: {backup_dir}")
        shutil.copytree(existing_dir, backup_dir)
        print(f"✅ Backup created\n")
    
    # Get fresh files
    fresh_files = glob.glob(f'{fresh_dir}/transactions_*.csv')
    
    if not fresh_files:
        print(f"❌ No transaction files found in '{fresh_dir}'")
        return
    
    results = []
    total_added = 0
    
    for fresh_file in sorted(fresh_files):
        filename = os.path.basename(fresh_file)
        existing_file = f'{existing_dir}/{filename}'
        account_name = filename.replace('transactions_', '').replace('.csv', '')
        
        if not os.path.exists(existing_file):
            print(f"⊕  {account_name}")
            print(f"    NEW FILE - Skipping (no existing data to merge with)")
            print()
            continue
        
        result = merge_account_data(existing_file, fresh_file, account_name, dry_run)
        
        if result.get('error'):
            print(f"❌ {account_name}")
            print(f"    Error: {result['error']}")
            print()
            continue
        
        results.append(result)
        
        if result['added_count'] > 0:
            status = "🔄" if dry_run else "✅"
            print(f"{status}  {account_name}")
            print(f"    Existing:  {result['existing_count']:,} transactions")
            print(f"    Adding:    {result['added_count']:,} transactions")
            print(f"    New Total: {result['new_total']:,} transactions")
            if dry_run:
                print(f"    [DRY RUN - No changes made]")
            else:
                print(f"    ✅ Merged and saved!")
            total_added += result['added_count']
        else:
            print(f"✓  {account_name}")
            print(f"    Already complete - {result['existing_count']:,} transactions")
        
        print()
    
    # Summary
    print("\n" + "="*80)
    print("SUMMARY")
    print("="*80)
    
    accounts_processed = len(results)
    accounts_changed = sum(1 for r in results if r['added_count'] > 0)
    
    print(f"Accounts Processed:        {accounts_processed}")
    print(f"Accounts Modified:         {accounts_changed}")
    print(f"Total Transactions Added:  {total_added}")
    
    if dry_run:
        print("\n" + "="*80)
        print("THIS WAS A DRY RUN - NO DATA WAS MODIFIED")
        print("="*80)
        print("\n💡 To perform actual merge, run:")
        print(f"   python3 tools/merge_missing.py {existing_dir} {fresh_dir} --execute")
    else:
        print("\n" + "="*80)
        print("MERGE COMPLETE")
        print("="*80)
        print(f"\n✅ Successfully added {total_added} missing transactions")
        print(f"📦 Backup saved to: {backup_dir}")
        print("\n💡 Validate merged data:")
        print(f"   python3 tools/validate_data.py {existing_dir}")
    
    print()

if __name__ == "__main__":
    import sys
    
    existing_dir = './data'
    fresh_dir = './data_full_test'
    dry_run = True
    
    if len(sys.argv) > 1:
        existing_dir = sys.argv[1]
    if len(sys.argv) > 2:
        fresh_dir = sys.argv[2]
    if len(sys.argv) > 3 and sys.argv[3] == '--execute':
        dry_run = False
    
    if not dry_run:
        print("\n⚠️  WARNING: About to perform ACTUAL MERGE")
        response = input("Are you sure? (yes/no): ")
        if response.lower() != 'yes':
            print("Cancelled.")
            sys.exit(0)
    
    merge_directories(existing_dir, fresh_dir, dry_run)

